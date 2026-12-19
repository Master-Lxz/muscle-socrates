"""核对文献身份和撤稿标记。exit 0 仅代表全部 verified，不证明结论成立。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote

import apilib
from search_papers import _normalize_doi, _normalize_title, med_query, med_results

OPENALEX_DOI = "https://api.openalex.org/works/doi:{doi}"
CROSSREF_DOI = "https://api.crossref.org/works/{doi}"
EUROPEPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def result(value, status, note="", *, title="", year=None, journal="", **extra):
    return dict(input=value, status=status, note=note, title=title, year=year, journal=journal, **extra)


def missing(exc):
    return isinstance(exc, HTTPError) and exc.code == 404


def check_doi(doi: str) -> dict:
    doi = _normalize_doi(doi)
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return result(doi, "invalid", "DOI 格式不正确")
    path = quote(doi, safe="/")
    try:
        work = apilib.http_json(OPENALEX_DOI.format(doi=path))
        if not isinstance(work, dict) or not work.get("display_name"):
            raise ValueError("OpenAlex 无可用书目")
    except Exception as first:
        try:
            item = apilib.http_json(CROSSREF_DOI.format(doi=path))["message"]
            found = _normalize_doi(item.get("DOI"))
            title = (item.get("title") or [""])[0]
        except Exception as second:
            if missing(first) and missing(second):
                return result(doi, "not_found", "两个来源均返回 404")
            return result(
                doi,
                "network_error",
                "无法完成核验，稍后重试",
                errors=[type(first).__name__, type(second).__name__],
            )
        if found and found != doi:
            return result(doi, "mismatch", "Crossref 返回了其他 DOI", title=title)
        return result(doi, "partial", "仅有 Crossref 书目，撤稿状态未核", title=title)

    found = _normalize_doi(work.get("doi") or (work.get("ids") or {}).get("doi"))
    meta = dict(
        title=work["display_name"],
        year=work.get("publication_year"),
        journal=((work.get("primary_location") or {}).get("source") or {}).get("display_name") or "",
    )
    if found and found != doi:
        return result(doi, "mismatch", "OpenAlex 返回了其他 DOI", **meta)
    if work.get("is_retracted") is True:
        return result(doi, "retracted", "已标注撤稿，不能作为支持证据", **meta)
    if not found or work.get("is_retracted") is not False:
        return result(doi, "partial", "缺少 DOI 或明确的撤稿标记", **meta)
    return result(doi, "verified", "OpenAlex 未标记撤稿", **meta)


def check_pmid(pmid: str) -> dict:
    value = f"PMID:{pmid}"
    try:
        data = apilib.http_json(
            EUROPEPMC_SEARCH,
            params={
                "query": med_query(f"EXT_ID:{pmid}"),
                "format": "json",
                "pageSize": 1,
                "resultType": "core",
            },
        )
        raw_hits = data["resultList"]["result"]
        hits = med_results(raw_hits)
        if raw_hits and not hits:
            return result(value, "mismatch", "Europe PMC 返回非 MED 记录，无法核实此 PMID")
        if not hits:
            return result(
                value,
                "not_found" if data.get("hitCount") == 0 else "network_error",
                "Europe PMC 未返回记录",
            )
        hit = hits[0]
        if str(hit.get("pmid") or hit.get("id")) != pmid:
            return result(value, "mismatch", "Europe PMC 标识不匹配")
        meta = dict(
            title=hit.get("title") or "", year=hit.get("pubYear"), journal=hit.get("journalTitle") or ""
        )
        types = (hit.get("pubTypeList") or {}).get("pubType") or []
        if any(str(t).casefold() == "retracted publication" for t in types):
            return result(value, "retracted", "Europe PMC 标记为已撤稿", **meta)
        if not hit.get("doi"):
            return result(value, "partial", "仅核实 PMID，撤稿状态未核", **meta)
        row = check_doi(hit["doi"])
        row.update(input=value, doi=hit["doi"])
        if (
            row["status"] == "verified"
            and meta["title"]
            and (_normalize_title(meta["title"]) != _normalize_title(row["title"]))
        ):
            row.update(status="mismatch", note="PMID 和 DOI 题名不一致，需核对原文")
        return row
    except Exception as exc:
        return result(value, "network_error", f"Europe PMC 查询异常 {type(exc).__name__}")


def check(x: str, expected_title: str | None = None) -> dict:
    x = (x or "").strip()
    match = re.fullmatch(r"(?i)(?:PMID:?\s*)?(\d{1,9})", x)
    row = check_pmid(match[1]) if match else check_doi(x)
    if (
        expected_title
        and row["title"]
        and row["status"] in {"verified", "partial"}
        and _normalize_title(row["title"]) != _normalize_title(expected_title)
    ):
        row.update(status="mismatch", note="题名与待引用记录不符，需核对原文")
    return row


def verify(ids, title=None, *, compact: bool = False):
    if title and len(ids) != 1:
        print(
            apilib.format_json({"all_verified": False, "error": "--title 只适用于一个 ID"}, compact=compact, indent=None)
        )
        return 2
    rows = [check(value, title) for value in ids]
    ok = bool(rows) and all(r["status"] == "verified" for r in rows)
    print(apilib.format_json({"all_verified": ok, "results": rows}, compact=compact, indent=None))
    return 0 if ok else 2


def main(argv=None):
    apilib.stdout_utf8()
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--title")
    parser.add_argument("--compact", action="store_true", help="输出紧凑单行 JSON（保留全部字段）")
    args = parser.parse_args(argv)
    return verify(args.ids, args.title, compact=args.compact)


if __name__ == "__main__":
    sys.exit(main())

"""三源文献检索与开放全文读取，保留来源、完整摘要和候选研究设计。"""

from __future__ import annotations

import argparse
import html
import json
import pathlib
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402

EUROPEPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUROPEPMC_FULLTEXT = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
OPENALEX_SEARCH = "https://api.openalex.org/works"
CROSSREF_SEARCH = "https://api.crossref.org/works"


def classify_study(row: dict) -> str:
    """仅按题名和索引类型初筛，不能用摘要中提及的其他研究推断设计。"""
    text = (str(row.get("title") or "") + " " + str(row.get("pubtype") or "")).casefold()
    if re.search(r"\bprotocols?\b|研究方案|研究计划", text):
        return "protocol"
    if re.search(r"\bretraction\b|retracted publication|erratum|corrigendum|correction:", text):
        return "notice"
    if re.search(r"meta[- ]analys(is|es)", text):
        return "meta_analysis"
    if "systematic review" in text:
        return "systematic_review"
    if re.search(r"\brandomi[sz]ed\b|\brct\b", text) and not re.search(r"non[- ]?randomi[sz]ed", text):
        return "rct"
    if "cohort" in text:
        return "cohort"
    if "cross-sectional" in text:
        return "cross_sectional"
    return "other"


def _normalize_title(title: str) -> str:
    title = unicodedata.normalize("NFKC", title or "").casefold()
    # \w 在 Python 3 默认保留中文等 Unicode 字母；不能只留 a-z，
    # 否则中文论文的标题会变成空串，跨源合并会失效。
    return re.sub(r"[^\w]+", "", title, flags=re.UNICODE)


def _normalize_doi(value: object) -> str:
    doi = str(value or "").strip().casefold()
    doi = re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    doi = doi.rstrip(".,;")
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    return doi


def _same_work(left, right):
    """共同 ID 必须一致。只靠题名时，拒绝合并年份或作者明显不同的记录。"""
    common = False
    for key in ("doi", "pmid", "pmcid"):
        a, b = left.get(key), right.get(key)
        if a and b:
            if str(a).casefold() != str(b).casefold():
                return False
            common = True
    if common:
        return True
    title = _normalize_title(left.get("title"))
    if not title or title != _normalize_title(right.get("title")):
        return False
    if left.get("year") and right.get("year") and str(left["year"]) != str(right["year"]):
        return False
    a, b = (set(re.findall(r"\w{3,}", (r.get("authors") or "").casefold())) for r in (left, right))
    return not (a and b and a.isdisjoint(b))


def merge_results(results_by_source: dict[str, list[dict]]) -> list[dict]:
    records = []
    for source, rows in results_by_source.items():
        for row in rows:
            if not row.get("error"):
                item = dict(row, sources=[source], doi=_normalize_doi(row.get("doi")) or None)
                item.setdefault("study_type", classify_study(item))
                if item.get("abstract"):
                    item["abstract_source"] = source
                records.append(item)
    # 先处理同时带 DOI 和 PMID 的记录，才能关联两端各缺一个 ID 的情况。
    records.sort(key=lambda r: sum(bool(r.get(k)) for k in ("doi", "pmid", "pmcid")), reverse=True)
    merged = []
    for item in records:
        candidates = [r for r in merged if _same_work(r, item)]
        exact = [
            r
            for r in candidates
            if any(item.get(k) and str(r.get(k)) == str(item[k]) for k in ("doi", "pmid", "pmcid"))
        ]
        candidates = exact or candidates
        if len(candidates) != 1:
            merged.append(item)
            continue
        current = candidates[0]
        for source in item["sources"]:
            if source not in current["sources"]:
                current["sources"].append(source)
        for field in ("doi", "pmid", "pmcid", "journal", "authors", "year", "title", "pubtype"):
            if not current.get(field) and item.get(field):
                current[field] = item[field]
        if len(item.get("abstract") or "") > len(current.get("abstract") or ""):
            for field in ("abstract", "abstract_source", "abstract_truncated", "abstract_sections"):
                current[field] = item.get(field)
        if item["study_type"] in {"protocol", "notice"} or current["study_type"] == "other":
            current["study_type"] = item["study_type"]
        if item.get("retracted") is True or current.get("retracted") is None:
            current["retracted"] = item.get("retracted")
        counts = [
            r.get("cited_by") for r in (current, item) if isinstance(r.get("cited_by"), (int, float))
        ]
        if counts:
            current["cited_by"] = max(counts)
    rank = {"meta_analysis": 4, "systematic_review": 4, "rct": 3, "cohort": 2, "cross_sectional": 1}
    for row in merged:
        row["screening"] = (
            "exclude"
            if row.get("retracted") or row["study_type"] in {"protocol", "notice"}
            else "read_abstract"
            if row.get("abstract")
            else "need_text"
        )
    return sorted(
        merged,
        key=lambda r: (
            {"read_abstract": 2, "need_text": 1, "exclude": 0}[r["screening"]],
            rank.get(r["study_type"], 0),
            str(r.get("year") or ""),
        ),
        reverse=True,
    )


def _clip(s: str | None, n: int | None = None) -> str:
    text = html.unescape(s or "")
    text = re.sub(r"</?(?:[a-zA-Z][\w:.-]*)(?:\s[^<>]*)?/?>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()[:n]


def _abstract_fields(item):
    text = item["abstract"]
    item["abstract_truncated"] = False  # 本地没有截断，不保证上游完整
    item["study_type"] = classify_study(item)
    headings = list(
        re.finditer(
            r"(?:^|(?<=[.!?])\s+|\s+)(Background|Objectives?|Purpose|Methods?|Results?|Conclusions?)"
            r"(?::\s*|\s+(?=[A-Z]))",
            text,
        )
    )
    sections = {}
    for i, match in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        sections.setdefault(match[1].lower(), []).append(text[match.end() : end].strip())
    item["abstract_sections"] = sections


def med_query(query: str) -> str:
    """对整条表达式限制来源，尤其要括住批量 EXT_ID 的 OR 条件。"""
    return f"({query}) AND (SRC:MED)"


def med_results(rows):
    """拒绝有明确非 MED 标记的结果，防止同号的其他来源参与 PMID 核对。"""
    return [r for r in rows if isinstance(r, dict) and r.get("source", "MED") == "MED"]


def europepmc(query: str, max_n: int) -> list[dict]:
    j = apilib.http_json(
        EUROPEPMC_SEARCH,
        params={
            "query": med_query(query),
            "format": "json",
            "pageSize": max_n,
            "resultType": "core",
        },
    )
    out = []
    for r in med_results(j.get("resultList", {}).get("result", [])):
        ptl = r.get("pubTypeList") or {}
        item = {
            "source": "europepmc",
            "title": _clip(r.get("title")),
            "authors": _clip(r.get("authorString"), 200),
            "year": r.get("pubYear"),
            "journal": r.get("journalTitle") or "",
            "doi": r.get("doi"),
            "pmid": r.get("pmid"),
            "pmcid": r.get("pmcid"),
            "cited_by": r.get("citedByCount"),
            "oa": r.get("isOpenAccess") == "Y",
            "pubtype": ptl.get("pubType") if isinstance(ptl, dict) else [],
            "abstract": _clip(r.get("abstractText")),
            "url": f"https://europepmc.org/article/{r.get('source', 'MED')}/{r.get('id')}",
        }
        item["retracted"] = True if "retracted publication" in str(item["pubtype"]).casefold() else None
        _abstract_fields(item)
        out.append(item)
    return out


def openalex(query: str, max_n: int) -> list[dict]:
    j = apilib.http_json(OPENALEX_SEARCH, params={"search": query, "per-page": max_n})
    out = []
    for r in j.get("results", []):
        abstract = ""
        inv = r.get("abstract_inverted_index")
        if inv:  # 倒排索引还原摘要
            pos: dict[int, str] = {}
            for word, idxs in inv.items():
                for i in idxs:
                    pos[i] = word
            abstract = " ".join(pos[i] for i in sorted(pos))
        venue = ((r.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
        auths = [
            a["author"]["display_name"]
            for a in r.get("authorships", [])[:4]
            if a.get("author", {}).get("display_name")
        ]
        item = {
            "source": "openalex",
            "title": _clip(r.get("display_name")),
            "authors": ", ".join(auths),
            "year": r.get("publication_year"),
            "journal": venue,
            "doi": (r.get("doi") or "").replace("https://doi.org/", ""),
            "pmid": ((r.get("ids") or {}).get("pmid") or "").rstrip("/").split("/")[-1] or None,
            "pmcid": None,
            "cited_by": r.get("cited_by_count"),
            "oa": bool((r.get("open_access") or {}).get("is_oa")),
            "retracted": r.get("is_retracted"),
            "abstract": _clip(abstract),
            "url": r.get("id"),
        }
        _abstract_fields(item)
        out.append(item)
    return out


def crossref(query: str, max_n: int) -> list[dict]:
    j = apilib.http_json(CROSSREF_SEARCH, params={"query.bibliographic": query, "rows": max_n})
    out = []
    for r in j.get("message", {}).get("items", []):
        year = None
        for k in ("published-print", "published-online", "issued"):
            dp = (r.get(k) or {}).get("date-parts") or [[None]]
            if dp and dp[0] and dp[0][0]:
                year = dp[0][0]
                break
        auths = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in r.get("author", [])[:4]]
        item = {
            "source": "crossref",
            "title": _clip((r.get("title") or [""])[0]),
            "authors": ", ".join(auths),
            "year": year,
            "journal": (r.get("container-title") or [""])[0] if r.get("container-title") else "",
            "doi": r.get("DOI"),
            "pmid": None,
            "pmcid": None,
            "cited_by": r.get("is-referenced-by-count"),
            "oa": None,
            "type": r.get("type"),
            "abstract": _clip(r.get("abstract")),
            "url": r.get("URL"),
        }
        _abstract_fields(item)
        out.append(item)
    return out


def fulltext(pmcid: str, out_path: str | None, *, compact: bool = False) -> int:
    pmcid = pmcid.strip().upper()
    if pmcid.isdigit():
        pmcid = "PMC" + pmcid
    if not re.fullmatch(r"PMC\d+", pmcid):
        print(apilib.format_json({"code": "INVALID_PMCID"}, compact=compact, indent=None))
        return 2
    try:
        raw = apilib.http_bytes(EUROPEPMC_FULLTEXT.format(pmcid=pmcid))
        article = ET.fromstring(raw)
        body = next((e for e in article.iter() if e.tag.split("}")[-1] == "body"), None)
        if (
            article.tag.split("}")[-1] != "article"
            or body is None
            or not "".join(body.itertext()).strip()
        ):
            print(apilib.format_json({"code": "NO_ARTICLE_BODY", "pmcid": pmcid}, compact=compact, indent=None))
            return 1
        text = " ".join(" ".join(article.itertext()).split())
        report = {"code": 0, "pmcid": pmcid, "chars": len(text)}
        if out_path:
            with pathlib.Path(out_path).open("x", encoding="utf8") as output:
                output.write(text)
            report["written"] = out_path
        else:
            report["text"] = text
    except (ET.ParseError, OSError, ValueError) as exc:
        print(
            apilib.format_json(
                {"code": "FULLTEXT_ERROR", "pmcid": pmcid, "message": str(exc)}, compact=compact, indent=None
            )
        )
        return 1
    print(apilib.format_json(report, compact=compact, indent=None))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("query", help="英文检索式，或子命令 fulltext")
    ap.add_argument("pmcid", nargs="?", help="fulltext 子命令的 PMCID")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--source", default="all", choices=["all", "europepmc", "openalex", "crossref"])
    ap.add_argument("--out", default=None)
    ap.add_argument("--compact", action="store_true", help="输出紧凑单行 JSON（保留全部字段）")
    a = ap.parse_args(argv)

    apilib.stdout_utf8()
    if a.query == "fulltext":
        if not a.pmcid:
            print(apilib.format_json({"code": -1, "message": "fulltext 需要 PMCID"}, compact=a.compact, indent=None))
            return 1
        return fulltext(a.pmcid, a.out, compact=a.compact)

    if a.max < 1 or a.max > 100:
        print(
            apilib.format_json(
                {"code": "INVALID_MAX", "message": "--max 必须在 1 到 100 之间"}, compact=a.compact, indent=None
            )
        )
        return 2

    sources = {
        "europepmc": europepmc,
        "openalex": openalex,
        "crossref": crossref,
    }
    if a.source != "all":
        sources = {a.source: sources[a.source]}
    results: dict = {}
    statuses: dict[str, str] = {}
    for name, fn in sources.items():
        try:
            results[name] = fn(a.query, a.max)
            statuses[name] = "ok" if results[name] else "empty"
        except Exception as e:  # noqa: BLE001
            statuses[name] = "error"
            results[name] = [{"error": str(e)}]
    merged = merge_results(results)
    report = {"query": a.query, "source_status": statuses, "results": results, "merged": merged}
    if a.out:
        try:
            with pathlib.Path(a.out).open("x", encoding="utf8") as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
        except OSError as exc:
            print(apilib.format_json({"code": "OUTPUT_ERROR", "message": str(exc)}, compact=a.compact, indent=None))
            return 1
        report = {
            "source_status": statuses,
            "written": a.out,
            "count": len(merged),
            "index": [{k: row.get(k) for k in ("doi", "pmid", "title", "screening")} for row in merged],
        }
    print(apilib.format_json(report, compact=a.compact, indent=None))
    return 0 if any(status in ("ok", "empty") for status in statuses.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

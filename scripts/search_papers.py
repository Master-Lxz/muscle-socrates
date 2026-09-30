"""循证文献检索三件套：Europe PMC + OpenAlex + Crossref（全部免 key）。

用法:
  python search_papers.py "protein intake muscle hypertrophy" [--max 8] [--source all|europepmc|openalex|crossref]
  python search_papers.py fulltext PMC1234567 [--out 全文.txt]   # Europe PMC OA 全文（深挖档用）
  （--out 时写 UTF-8 文件；stdout 输出 JSON 摘要）

统一输出字段: title/authors/year/journal/doi/pmid/pmcid/cited_by/oa/abstract/source/url。
单源失败不影响其他源（错误写进该源槽位）。本机 PubMed E-utilities 被 DNS 污染，禁用。
"""
from __future__ import annotations

import argparse
import html
import json
import pathlib
import re
import sys
import unicodedata

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402

EUROPEPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUROPEPMC_FULLTEXT = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
OPENALEX_SEARCH = "https://api.openalex.org/works"
CROSSREF_SEARCH = "https://api.crossref.org/works"

def classify_study(row: dict) -> str:
    text = " ".join(str(row.get(k) or "") for k in ("title", "abstract", "pubtype")).casefold()
    if "meta-analysis" in text or "systematic review" in text:
        return "meta_analysis"
    if "randomized controlled trial" in text or "randomised controlled trial" in text or "randomized" in text:
        return "rct"
    if "cohort" in text or "prospective" in text:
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
    return doi.rstrip(".,;)")


def merge_results(results_by_source: dict[str, list[dict]]) -> list[dict]:
    """Merge duplicate records using DOI, PMID, then normalized title."""
    merged: dict[str, dict] = {}
    for source, rows in results_by_source.items():
        for row in rows:
            if row.get("error"):
                continue
            doi = _normalize_doi(row.get("doi"))
            pmid = str(row.get("pmid") or "").strip()
            title = _normalize_title(row.get("title", ""))
            key = f"doi:{doi}" if doi else (f"pmid:{pmid}" if pmid else f"title:{title}")
            if key == "title:":
                key += f"{source}:{len(merged)}"
            if key not in merged:
                merged[key] = {**row, "sources": [source]}
                continue
            current = merged[key]
            if source not in current["sources"]:
                current["sources"].append(source)
            for field in ("doi", "pmid", "pmcid", "abstract", "journal", "authors", "year", "title"):
                if not current.get(field) and row.get(field):
                    current[field] = row[field]
            study_rank = {"meta_analysis": 4, "rct": 3, "cohort": 2,
                          "cross_sectional": 1, "other": 0}
            if study_rank.get(row.get("study_type"), 0) > study_rank.get(current.get("study_type"), 0):
                current["study_type"] = row.get("study_type")
            if row.get("retracted") is True:
                current["retracted"] = True
            counts = [n for n in (current.get("cited_by"), row.get("cited_by")) if isinstance(n, (int, float))]
            if counts:
                current["cited_by"] = max(counts)
    return sorted(
        merged.values(),
        key=lambda row: (not bool(row.get("retracted")),
                         {"meta_analysis": 4, "rct": 3, "cohort": 2,
                          "cross_sectional": 1, "other": 0}.get(row.get("study_type"), 0),
                         bool(row.get("abstract")),
                         int(row.get("year") or 0), int(row.get("cited_by") or 0)),
        reverse=True,
    )


def _clip(s: str | None, n: int = 1400) -> str:
    # 先 unescape 再去标签：Europe PMC 的标签是转义形式（&lt;i&gt;），
    # 顺序反了会让标签在 unescape 后"复活"混进正文
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)  # 兜底二次转义（&amp;lt; 之类）
    return re.sub(r"\s+", " ", s).strip()[:n]


def europepmc(query: str, max_n: int) -> list[dict]:
    j = apilib.http_json(EUROPEPMC_SEARCH, params={
        "query": f"({query}) AND (SRC:MED)", "format": "json",
        "pageSize": max_n, "resultType": "core"})
    out = []
    for r in j.get("resultList", {}).get("result", []):
        ptl = r.get("pubTypeList") or {}
        item = {
            "source": "europepmc",
            "title": _clip(r.get("title"), 300),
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
        item["study_type"] = classify_study(item)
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
        auths = [a["author"]["display_name"] for a in r.get("authorships", [])[:4]
                 if a.get("author", {}).get("display_name")]
        item = {
            "source": "openalex",
            "title": _clip(r.get("display_name"), 300),
            "authors": ", ".join(auths),
            "year": r.get("publication_year"),
            "journal": venue,
            "doi": (r.get("doi") or "").replace("https://doi.org/", ""),
            "pmid": None, "pmcid": None,
            "cited_by": r.get("cited_by_count"),
            "oa": bool((r.get("open_access") or {}).get("is_oa")),
            "retracted": r.get("is_retracted"),
            "abstract": _clip(abstract),
            "url": r.get("id"),
        }
        item["study_type"] = classify_study(item)
        out.append(item)
    return out


def crossref(query: str, max_n: int) -> list[dict]:
    j = apilib.http_json(CROSSREF_SEARCH, params={
        "query.bibliographic": query, "rows": max_n})
    out = []
    for r in j.get("message", {}).get("items", []):
        year = None
        for k in ("published-print", "published-online", "issued"):
            dp = (r.get(k) or {}).get("date-parts") or [[None]]
            if dp and dp[0] and dp[0][0]:
                year = dp[0][0]
                break
        auths = [f"{a.get('given', '')} {a.get('family', '')}".strip()
                 for a in r.get("author", [])[:4]]
        item = {
            "source": "crossref",
            "title": _clip((r.get("title") or [""])[0], 300),
            "authors": ", ".join(auths),
            "year": year,
            "journal": (r.get("container-title") or [""])[0] if r.get("container-title") else "",
            "doi": r.get("DOI"),
            "pmid": None, "pmcid": None,
            "cited_by": r.get("is-referenced-by-count"),
            "oa": None,
            "type": r.get("type"),
            "abstract": _clip(r.get("abstract")),
            "url": r.get("URL"),
        }
        item["study_type"] = classify_study(item)
        out.append(item)
    return out


def fulltext(pmcid: str, out_path: str | None) -> int:
    pmcid = pmcid.upper()
    if not pmcid.startswith("PMC"):
        pmcid = "PMC" + pmcid
    raw = apilib.http_bytes(EUROPEPMC_FULLTEXT.format(pmcid=pmcid))
    xml = raw.decode("utf-8", "replace")
    xml = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", xml, flags=re.S)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml)).strip()
    if out_path:
        pathlib.Path(out_path).write_text(text, "utf-8")
        print(json.dumps({"code": 0, "pmcid": pmcid, "chars": len(text),
                          "written": out_path}))
    else:
        print(json.dumps({"code": 0, "pmcid": pmcid, "chars": len(text), "text": text[:60000]},
                         ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("query", help="英文检索式，或子命令 fulltext")
    ap.add_argument("pmcid", nargs="?", help="fulltext 子命令的 PMCID")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--source", default="all",
                    choices=["all", "europepmc", "openalex", "crossref"])
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    apilib.stdout_utf8()
    if a.query == "fulltext":
        if not a.pmcid:
            print(json.dumps({"code": -1, "message": "fulltext 需要 PMCID"}))
            return 1
        return fulltext(a.pmcid, a.out)

    if a.max < 1 or a.max > 100:
        print(json.dumps({"code": "INVALID_MAX", "message": "--max 必须在 1 到 100 之间"},
                         ensure_ascii=False))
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
            results[name] = []
            statuses[name] = "error"
            results[name] = [{"error": str(e)}]
    flat = {name: rows for name, rows in results.items() if name in sources}
    merged = merge_results(flat)
    print(json.dumps({"query": a.query, "source_status": statuses,
                      "results": results, "merged": merged}, ensure_ascii=False))
    return 0 if any(status in ("ok", "empty") for status in statuses.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

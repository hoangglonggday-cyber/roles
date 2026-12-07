"""
Standalone zero-dependency script that fetches ALL currently open EXPERT roles
from micro1.ai's public job portal and writes bridge_page/jobs.json.
Can be run locally or automatically on a schedule via GitHub Actions.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PORTAL_URL = "https://prod-api.micro1.ai/api/v1/job/portal"
OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs.json")


SLUG_LABELS = {
    "software-engineering": "Software Engineering",
    "ai-machine-learning": "AI & Machine Learning",
    "applied-engineering": "Applied Engineering",
    "sciences-research": "Sciences & Research",
    "medicine": "Medicine & Healthcare",
    "law": "Law & Legal",
    "finance": "Finance",
    "business-operations": "Business & Operations",
    "language-audio": "Languages & Audio",
    "arts-design": "Arts & Design",
    "sales-marketing": "Sales & Marketing",
    "robotics": "Robotics",
    "generalist": "Generalist",
    "education": "Education",
    "cybersecurity": "Cybersecurity",
    "data-analysis": "Data & Analytics",
    "retail-hospitality": "Retail & Hospitality",
    "skilled-trades-construction": "Skilled Trades",
    "humanities": "Humanities",
}


def _format_unknown_slug(slug: str) -> str:
    """Automatically converts any future micro1 domain_slug (e.g. 'clean-energy') into a clean label."""
    parts = [p for p in slug.replace("_", "-").split("-") if p]
    return " ".join(p.upper() if p in ("ai", "ml", "it", "hr", "qa") else p.capitalize() for p in parts)


def categorize_job(title: str, skills: list[str], domain_slug: str) -> str:
    slug = (domain_slug or "").strip().lower()
    # 1. Prefer micro1's own official domain_slug (100% future-proof for new industries!)
    if slug and slug != "other":
        return SLUG_LABELS.get(slug) or _format_unknown_slug(slug)

    # 2. Fallback keyword classifier only when micro1 left domain_slug as 'other'
    blob = f"{title} {' '.join(skills)}".lower()
    if any(k in blob for k in ("medical", "physician", "doctor", "nurse", "clinician", "oncolog", "radiolog", "pharma", "bio", "biology", "chemistry", "healthcare")):
        return "Medicine & Healthcare"
    if any(k in blob for k in ("machine learning", "ai/ml", "ai trainer", "ai safety", "llm", "cuda", "gpu", "jailbreak", "prompt-injection")):
        return "AI & Machine Learning"
    if any(k in blob for k in ("software", "full-stack", "fullstack", "backend", "frontend", "python", "typescript", "javascript", "rust", "c++", "java", "devops", "game dev", "unreal", "godot")):
        return "Software Engineering"
    if any(k in blob for k in ("cybersecurity", "security", "penetration")):
        return "Cybersecurity"
    if any(k in blob for k in ("physics", "math", "mathematics", "lean 4", "quantum", "statistics", "phd", "postdoc", "researcher")):
        return "Sciences & Research"
    if any(k in blob for k in ("attorney", "lawyer", "legal", "counsel", "paralegal", "litigat", "compliance", "patent")):
        return "Law & Legal"
    if any(k in blob for k in ("finance", "financial", "investment", "banking", "accounting", "cpa", "cfa", "tax", "audit", "underwriter", "economist")):
        return "Finance"
    if any(k in blob for k in ("bilingual", "language", "translat", "linguist", "voice", "audio", "spanish", "french", "german", "japanese", "korean", "chinese", "arabic", "vietnamese", "portuguese", "hindi", "italian", "polish")):
        return "Languages & Audio"
    if any(k in blob for k in ("video", "music", "photo", "design", "ux", "ui", "creative", "writer", "writing", "editor", "illustrator", "animation", "3d")):
        return "Arts & Design"
    if any(k in blob for k in ("generalist",)):
        return "Generalist"
    return "Other Specialists"


def _safe_int(val) -> int:
    try:
        return int(round(float(val or 0)))
    except (TypeError, ValueError):
        return 0


def fetch_all_jobs(max_pages: int = 25, per_page: int = 40) -> list[dict]:
    seen: dict[str, dict] = {}
    for page in range(1, max_pages + 1):
        url = f"{PORTAL_URL}?{urllib.parse.urlencode({'page': page, 'limit': per_page, 'keyword': ''})}"
        body = json.dumps({"action": "get_all_jobs", "filters": {"type": ["EXPERT"]}}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (compatible; RoleDirectorySync/1.0)",
            },
        )
        payload = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    if resp.status == 200:
                        payload = json.loads(resp.read().decode("utf-8"))
                        break
            except Exception:
                if attempt == 1:
                    raise
        if not payload:
            break
        items = payload.get("data") or []
        if not items:
            break
        for item in items:
            jid = str(item.get("job_id") or "").strip()
            title = " ".join(str(item.get("job_name") or "").split())
            if not jid or not title:
                continue
            rate = item.get("ideal_hourly_rate") or {}
            h_min = _safe_int(rate.get("min"))
            h_max = _safe_int(rate.get("max"))
            skills = [str(s).strip() for s in (item.get("skills") or []) if str(s).strip()][:6]
            domain_slug = str(item.get("domain_slug") or "").strip()
            date_posted = str(item.get("date_posted") or "").strip()[:10]
            seen[jid] = {
                "id": jid,
                "title": title,
                "min": h_min,
                "max": h_max,
                "skills": skills,
                "category": categorize_job(title, skills, domain_slug),
                "posted": date_posted,
            }
        if len(items) < per_page:
            break

    # Sort by highest pay first, then most recent, then title
    jobs = sorted(
        seen.values(),
        key=lambda j: (-(j["max"] or j["min"]), -(j["min"]), j["title"].lower()),
    )
    return jobs


def main() -> None:
    jobs = fetch_all_jobs()
    # Safety guard: never wipe live jobs.json if upstream API has a temporary outage
    if len(jobs) < 20:
        raise SystemExit(f"Aborted: fetched only {len(jobs)} jobs (upstream API may be temporarily degraded). Keeping existing jobs.json.")
    out = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "count": len(jobs),
        "jobs": jobs,
    }
    tmp_path = OUT_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, OUT_PATH)

    cats: dict[str, int] = {}
    for j in jobs:
        cats[j["category"]] = cats.get(j["category"], 0) + 1
    print(f"Wrote {len(jobs)} jobs to {OUT_PATH}")
    for k, v in sorted(cats.items(), key=lambda kv: -kv[1]):
        print(f"  - {k}: {v}")


if __name__ == "__main__":
    main()

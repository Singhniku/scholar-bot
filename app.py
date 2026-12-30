"""
Scholar-Bot Streamlit Web UI
Run: streamlit run app.py
"""
import html
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st
from dotenv import load_dotenv

from src import apply_panel, demo, user_details as ud
from src.approvals import ApprovalBoard, job_key
from src.keys import clean_key

load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="Scholar-Bot | ATS Resume Optimizer",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)
DEMO = demo.is_demo()

st.markdown("""
<style>
.main-header{font-size:2.4rem;font-weight:700;color:#3b7dc4;margin-bottom:0.1rem}
.sub-header{font-size:1rem;color:#666;margin-bottom:1.2rem}
.job-card{border:1px solid #dce6f5;border-radius:12px;padding:1rem 1.2rem;
          margin-bottom:0.8rem;background:#fafcff;transition:border .2s}
.job-card:hover{border-color:#2d6a9f;background:#f0f6ff}
.badge{display:inline-block;padding:2px 10px;border-radius:20px;
       font-size:.75rem;font-weight:600;margin:2px}
.badge-green {background:#d4edda;color:#155724}
.badge-blue  {background:#cce5ff;color:#004085}
.badge-orange{background:#fff3cd;color:#856404}
.badge-red   {background:#f8d7da;color:#721c24}
.badge-grey  {background:#e9ecef;color:#495057}
.warn-box{background:#fff8e1;border-left:4px solid #ffc107;
          border-radius:6px;padding:0.7rem 1rem;margin-bottom:1rem;font-size:.9rem;color:#5c4400}
</style>
""", unsafe_allow_html=True)


# ── Helpers ───────────────────────────────────────────────────────────────────
def score_badge(score: float, fallback: bool = False) -> str:
    tag = " (keyword)" if fallback else ""
    if score >= 80:
        return f'<span class="badge badge-green">Excellent {score:.0f}%{tag}</span>'
    elif score >= 60:
        return f'<span class="badge badge-blue">Good {score:.0f}%{tag}</span>'
    elif score >= 40:
        return f'<span class="badge badge-orange">Fair {score:.0f}%{tag}</span>'
    return f'<span class="badge badge-red">Low {score:.0f}%{tag}</span>'


def fmt_date(dt) -> str:
    if not dt:
        return "Unknown"
    if isinstance(dt, str):
        return dt
    return dt.strftime("%b %d, %Y")


def _escaped(value: Any) -> Any:
    """Escape resume / job text before it goes into raw HTML."""
    if isinstance(value, str):
        return html.escape(value)
    if isinstance(value, list):
        return [_escaped(v) for v in value]
    if isinstance(value, dict):
        return {k: _escaped(v) for k, v in value.items()}
    return value


def _ai_available(provider: str, google_key: str, anthropic_key: str) -> bool:
    return bool(google_key if provider == "gemini" else anthropic_key)


# ── ATS audit ─────────────────────────────────────────────────────────────────
_ATS_SYSTEM = (
    "You are a senior ATS (Applicant Tracking System) expert. "
    "Score resumes and give precise, actionable improvement suggestions. "
    "Respond with valid JSON only — no markdown fences."
)

_ATS_KEYWORD_RULES = [
    ("contact_info",   "Has name + email + phone",          20),
    ("summary",        "Has professional summary/objective", 15),
    ("skills_section", "Has dedicated skills section",       15),
    ("experience",     "Has work experience with bullets",   20),
    ("education",      "Has education section",              10),
    ("keywords",       "Contains 10+ technical keywords",    10),
    ("length",         "Resume length 400-1200 words",       10),
]

def _ats_audit_keyword(text: str, rd: dict) -> dict[str, Any]:
    """Keyword-only ATS audit — no AI call."""
    score = 0
    word_count = len(text.split())

    rules_result = {
        "contact_info":   bool(rd.get("email") and rd.get("phone")),
        "summary":        bool(rd.get("summary") and len(rd.get("summary","")) > 30),
        "skills_section": len(rd.get("technical_skills",[])) > 0,
        "experience":     len(rd.get("experience",[])) > 0 or
                          any(k in text.lower() for k in ["experience","worked at","company"]),
        "education":      len(rd.get("education",[])) > 0 or
                          any(k in text.lower() for k in ["degree","university","college","b.s","m.s","phd"]),
        "keywords":       len(rd.get("all_keywords",[])) >= 10,
        "length":         400 <= word_count <= 1200,
    }

    suggestions, passed = [], []
    for key, label, pts in _ATS_KEYWORD_RULES:
        if rules_result[key]:
            score += pts
            passed.append(label)
        else:
            _suggestion_map = {
                "contact_info":   "Add your email and phone number clearly at the top.",
                "summary":        "Add a 2-4 sentence professional summary highlighting key skills.",
                "skills_section": "Add a dedicated 'Skills' section with your technical skills.",
                "experience":     "Add work experience with company name, title, dates, and bullet points.",
                "education":      "Add your education — degree, institution, year.",
                "keywords":       "Add more relevant technical keywords to pass ATS filters.",
                "length":         f"Resume is {word_count} words — ideal range is 400-1200 words.",
            }
            suggestions.append(_suggestion_map[key])

    return {
        "score": score,
        "passed": passed,
        "suggestions": suggestions,
        "word_count": word_count,
        "mode": "keyword",
        "ai_suggestions": [],
    }


def _ats_audit(text: str, rd: dict, has_ai: bool,
               ai_provider: str, google_key: str, anthropic_key: str) -> dict[str, Any]:
    """Full ATS audit — AI-powered when available, keyword fallback otherwise."""
    base = _ats_audit_keyword(text, rd)

    if not has_ai:
        return base

    try:
        client = _get_ai_client(ai_provider, google_key, anthropic_key)
        prompt = f"""Analyse this resume for ATS compliance and return JSON:
{{
  "ats_score": 0-100,
  "format_issues": ["issue 1", "issue 2"],
  "missing_sections": ["section 1"],
  "keyword_gaps": ["missing keyword 1"],
  "weak_bullets": ["original bullet → suggested rewrite"],
  "summary_suggestion": "improved summary text",
  "top_improvements": ["most impactful change 1", "most impactful change 2", "most impactful change 3"]
}}

Resume text (first 3000 chars):
{text[:3000]}"""
        resp = client.generate(_ATS_SYSTEM, prompt, max_tokens=1500)
        resp = resp.strip()
        if resp.startswith("```"):
            lines = resp.split("\n")
            resp = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        ai_result = json.loads(resp)
        base["score"]           = ai_result.get("ats_score", base["score"])
        base["ai_suggestions"]  = ai_result.get("top_improvements", [])
        base["format_issues"]   = ai_result.get("format_issues", [])
        base["missing_sections"]= ai_result.get("missing_sections", [])
        base["keyword_gaps"]    = ai_result.get("keyword_gaps", [])
        base["weak_bullets"]    = ai_result.get("weak_bullets", [])
        base["summary_suggestion"] = ai_result.get("summary_suggestion", "")
        base["mode"]            = "ai"
    except Exception as e:
        logger.warning(f"AI ATS audit failed, using keyword score: {type(e).__name__}")

    return base


def _normalize_resume(rd: Any) -> dict:
    """
    Ensure resume_data is a dict with the expected shape and types.
    Handles AI/JSON outputs that may return strings where lists are expected,
    or dicts where lists of dicts are expected.
    """
    if not isinstance(rd, dict):
        return {}

    def _as_list(v):
        if v is None: return []
        if isinstance(v, list): return v
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return [v]

    def _as_str(v):
        if v is None: return ""
        if isinstance(v, (list, tuple)):
            return ", ".join(str(x) for x in v)
        return str(v)

    def _as_int(v):
        if v in (None, ""): return 0
        if isinstance(v, bool): return int(v)
        if isinstance(v, (int, float)):
            try: return int(v)
            except (TypeError, ValueError): return 0
        # Strings: extract leading digits — "5+", "5 years", "5.5 yrs" → 5
        import re as _re
        m = _re.search(r"\d+", str(v))
        return int(m.group(0)) if m else 0

    norm: dict = {}
    for k in ("name","email","phone","location","linkedin","linkedin_url",
              "summary","current_title"):
        norm[k] = _as_str(rd.get(k, ""))
    norm["experience_years"] = _as_int(rd.get("experience_years", 0))

    for k in ("technical_skills","soft_skills","tools","languages","frameworks",
              "certifications","all_keywords","optimization_notes","added_keywords"):
        norm[k] = [_as_str(x) for x in _as_list(rd.get(k, []))]

    # Experience: list of dicts. We always RECOMPUTE tenure and the total
    # experience_years from the duration strings, because AI extractors
    # frequently miscalculate or return placeholder values like 3 / "3+".
    from src.fallback_extractor import _tenure_text, _DATE_RANGE_RE, _calc_years_experience

    exp_norm: list[dict] = []
    duration_strings: list[str] = []
    for e in _as_list(rd.get("experience", [])):
        if isinstance(e, dict):
            duration = _as_str(e.get("duration",""))
            tenure   = _as_str(e.get("tenure",""))
            # Recompute tenure from the duration if missing
            if duration and not tenure:
                m = _DATE_RANGE_RE.search(duration)
                if m:
                    tenure = _tenure_text(m.group(1), m.group(2))
            duration_strings.append(duration)
            exp_norm.append({
                "title":         _as_str(e.get("title","")),
                "company":       _as_str(e.get("company","")),
                "duration":      duration,
                "tenure":        tenure,
                "location":      _as_str(e.get("location","")),
                "achievements":  [_as_str(a) for a in _as_list(e.get("achievements",[]))],
            })
    norm["experience"] = exp_norm

    # Authoritative experience_years: sum of merged duration ranges.
    # Trust this over whatever the AI returned (AI returned "3" for a
    # 5-year resume in user testing).
    if duration_strings:
        recomputed = _calc_years_experience("\n".join(duration_strings))
        if recomputed > 0:
            norm["experience_years"] = recomputed

    # Education
    edu_norm: list[dict] = []
    for e in _as_list(rd.get("education", [])):
        if isinstance(e, dict):
            edu_norm.append({
                "institution": _as_str(e.get("institution","")),
                "degree":      _as_str(e.get("degree","")),
                "year":        _as_str(e.get("year","")),
                "gpa":         _as_str(e.get("gpa","")),
            })
        elif isinstance(e, str):
            edu_norm.append({"institution": e, "degree":"", "year":"", "gpa":""})
    norm["education"] = edu_norm

    # Projects
    proj_norm: list[dict] = []
    for p in _as_list(rd.get("projects", [])):
        if isinstance(p, dict):
            proj_norm.append({
                "name":         _as_str(p.get("name","")),
                "description":  _as_str(p.get("description","")),
                "technologies": [_as_str(t) for t in _as_list(p.get("technologies",[]))],
            })
    norm["projects"] = proj_norm

    norm["_fallback"] = bool(rd.get("_fallback", False))
    return norm


def _render_resume_viewer(rd: dict, *, key_prefix: str = "rv"):
    """
    Render a resume_data dict in a paper-resume layout: name, contact line,
    summary, skills, work history with bullets, education, certifications.
    Used for both the parsed Resume Snapshot and the Optimised Resume preview.
    """
    rd = _escaped(rd or {})
    name     = rd.get("name", "") or ""
    email    = rd.get("email", "") or ""
    phone    = rd.get("phone", "") or ""
    loc      = rd.get("location", "") or ""
    linkedin = rd.get("linkedin_url", "") or rd.get("linkedin", "") or ""
    contact  = " · ".join(p for p in [email, phone, loc, linkedin] if p)

    # The resume "page" — single white container so it reads as a document
    with st.container(border=True):
        # Name banner
        st.markdown(
            f"<div style='font-size:2.0rem;font-weight:800;"
            f"color:#1e3a5f;letter-spacing:.5px;line-height:1.1;"
            f"padding-bottom:.2rem'>{name or 'Unnamed'}</div>",
            unsafe_allow_html=True,
        )
        if contact:
            st.markdown(
                f"<div style='font-size:.9rem;color:#666;"
                f"padding-bottom:.6rem;border-bottom:2px solid #1e3a5f'>"
                f"{contact}</div>",
                unsafe_allow_html=True,
            )
        # Title / current role line
        if rd.get("current_title"):
            st.markdown(
                f"<div style='font-size:1.05rem;font-weight:600;color:#2d6a9f;"
                f"padding:.5rem 0 .2rem 0'>{rd['current_title']}"
                + (f" &nbsp;·&nbsp; <span style='color:#888;font-weight:400'>"
                   f"{rd.get('experience_years',0)} yrs experience</span>"
                   if rd.get('experience_years') else "")
                + "</div>",
                unsafe_allow_html=True,
            )

        def section(title):
            st.markdown(
                f"<div style='font-size:.95rem;font-weight:700;color:#1e3a5f;"
                f"text-transform:uppercase;letter-spacing:1px;"
                f"border-bottom:1px solid #dce6f5;padding:.7rem 0 .25rem 0;"
                f"margin-top:.4rem'>{title}</div>",
                unsafe_allow_html=True,
            )

        # Summary
        if rd.get("summary"):
            section("Professional Summary")
            st.markdown(
                f"<div style='font-size:.92rem;color:#222;line-height:1.4;"
                f"padding:.3rem 0'>{rd['summary']}</div>",
                unsafe_allow_html=True,
            )

        # Skills
        all_tech = list(dict.fromkeys(
            (rd.get("technical_skills", []) or []) +
            (rd.get("frameworks", [])      or []) +
            (rd.get("tools", [])           or []) +
            (rd.get("languages", [])       or [])))
        soft = rd.get("soft_skills", []) or []
        if all_tech or soft:
            section("Skills")
            if all_tech:
                st.markdown(
                    "<div style='padding:.3rem 0'>"
                    + " ".join(f'<span class="badge badge-blue">{s}</span>'
                                for s in all_tech)
                    + "</div>",
                    unsafe_allow_html=True,
                )
            if soft:
                st.markdown(
                    f"<div style='font-size:.85rem;color:#555;padding:.2rem 0'>"
                    f"<b>Soft skills:</b> {', '.join(soft)}</div>",
                    unsafe_allow_html=True,
                )

        # Experience
        if rd.get("experience"):
            section(f"Work Experience  ·  {len(rd['experience'])} roles  ·  "
                    f"{rd.get('experience_years', 0)} yrs total")
            for exp in rd["experience"]:
                title    = exp.get("title", "")    or ""
                company  = exp.get("company", "")  or ""
                duration = exp.get("duration", "") or ""
                tenure   = exp.get("tenure", "")   or ""
                location = exp.get("location", "") or ""

                head = " — ".join(p for p in [title, company] if p)
                meta = " · ".join(p for p in [
                    duration, (f"⏱ {tenure}" if tenure else ""),
                    (f"📍 {location}" if location else "")] if p)

                st.markdown(
                    f"<div style='padding:.4rem 0 .1rem 0'>"
                    f"<span style='font-weight:600;color:#1e3a5f;font-size:1rem'>"
                    f"{head}</span></div>",
                    unsafe_allow_html=True,
                )
                if meta:
                    st.markdown(
                        f"<div style='color:#666;font-size:.82rem;"
                        f"padding-bottom:.3rem'>{meta}</div>",
                        unsafe_allow_html=True,
                    )
                for ach in exp.get("achievements", []) or []:
                    st.markdown(
                        f"<div style='padding-left:1.2rem;font-size:.9rem;"
                        f"line-height:1.45;color:#222;text-indent:-.7rem'>"
                        f"• {ach}</div>",
                        unsafe_allow_html=True,
                    )

        # Projects
        if rd.get("projects"):
            section("Projects")
            for proj in rd["projects"]:
                techs = ", ".join(proj.get("technologies", []) or [])
                st.markdown(
                    f"<div style='padding:.3rem 0'>"
                    f"<span style='font-weight:600;color:#1e3a5f'>"
                    f"{proj.get('name','')}</span>"
                    + (f" <span style='color:#888;font-size:.8rem'>"
                       f"[{techs}]</span>" if techs else "")
                    + "</div>",
                    unsafe_allow_html=True,
                )
                if proj.get("description"):
                    st.markdown(
                        f"<div style='padding-left:1.2rem;font-size:.9rem;"
                        f"color:#222'>{proj['description']}</div>",
                        unsafe_allow_html=True,
                    )

        # Education
        if rd.get("education"):
            section("Education")
            for edu in rd["education"]:
                head = edu.get("institution", "")
                meta = " · ".join(p for p in [
                    edu.get("degree", ""), edu.get("year", ""),
                    edu.get("gpa", "")] if p)
                st.markdown(
                    f"<div style='padding:.3rem 0'>"
                    f"<span style='font-weight:600;color:#1e3a5f'>{head}</span>"
                    + (f"<div style='color:#666;font-size:.82rem'>{meta}</div>"
                       if meta else "")
                    + "</div>",
                    unsafe_allow_html=True,
                )

        # Certifications
        if rd.get("certifications"):
            section("Certifications")
            for cert in rd["certifications"]:
                st.markdown(
                    f"<div style='padding:.15rem 0 .15rem 1.2rem;"
                    f"font-size:.9rem;text-indent:-.7rem'>• {cert}</div>",
                    unsafe_allow_html=True,
                )


def _merge_optimized_with_original(opt_res: dict, original: dict) -> dict:
    """
    AI optimisers often drop fields they're not actively rewriting (education,
    projects, certifications, even tools/frameworks). They also occasionally
    return achievements as plain strings or with the original bullets stripped.

    This merger keeps the AI's rewrites where present and falls back to the
    original resume for anything the AI dropped — so the rendered/downloaded
    resume is always at least as complete as what the user uploaded.
    """
    if not isinstance(opt_res, dict) or not isinstance(original, dict):
        return opt_res or {}

    merged = dict(opt_res)

    # Contact + identity — always prefer the original (AI sometimes blanks these)
    for key in ("name", "email", "phone", "location", "linkedin"):
        if not merged.get(key) and original.get(key):
            merged[key] = original[key]

    # Lists — restore from original when AI returned empty/missing
    for key in ("education", "projects", "certifications",
                 "soft_skills", "languages", "frameworks", "tools"):
        if not merged.get(key) and original.get(key):
            merged[key] = original[key]

    # Experience — keep AI version if it has content, but for each role
    # ensure the bullets aren't empty (fall back to original's bullets for
    # the matching company).
    ai_exp = merged.get("experience") or []
    orig_exp = original.get("experience") or []

    if not ai_exp and orig_exp:
        merged["experience"] = orig_exp
    else:
        orig_by_company = {(e.get("company","") or "").lower(): e
                            for e in orig_exp}
        fixed: list[dict] = []
        for e in ai_exp:
            if not isinstance(e, dict):
                continue
            ec = e if e.get("achievements") else dict(e)
            if not ec.get("achievements"):
                fb = orig_by_company.get((e.get("company","") or "").lower())
                if fb and fb.get("achievements"):
                    ec["achievements"] = list(fb["achievements"])
            # Carry over duration/tenure/location if AI dropped them
            fb = orig_by_company.get((e.get("company","") or "").lower())
            if fb:
                for k in ("duration","tenure","location"):
                    if not ec.get(k) and fb.get(k):
                        ec[k] = fb[k]
            fixed.append(ec)
        merged["experience"] = fixed

    # Always carry the resume_data's all_keywords so the ATS keyword count
    # check has data to work with.
    if not merged.get("all_keywords") and original.get("all_keywords"):
        merged["all_keywords"] = original["all_keywords"]

    # Make sure technical_skills is a non-empty union of both
    orig_tech = list(original.get("technical_skills", []) or [])
    ai_tech   = list(merged.get("technical_skills", []) or [])
    seen = {s.lower() for s in ai_tech}
    for s in orig_tech:
        if s.lower() not in seen:
            ai_tech.append(s); seen.add(s.lower())
    merged["technical_skills"] = ai_tech

    # If AI didn't supply optimization_notes / added_keywords, infer them
    if not merged.get("optimization_notes"):
        notes = []
        if merged.get("summary") and merged.get("summary") != original.get("summary"):
            notes.append("Rewrote professional summary to mirror job keywords.")
        if len(ai_tech) > len(orig_tech):
            notes.append(f"Added {len(ai_tech) - len(orig_tech)} new "
                          f"keywords to the skills section.")
        for new_e, old_e in zip(merged.get("experience", []), orig_exp):
            new_a = new_e.get("achievements", [])
            old_a = old_e.get("achievements", [])
            if new_a != old_a:
                notes.append(
                    f"Rewrote {len(new_a)} bullet points for "
                    f"{new_e.get('company','this role')}.")
                break
        if not notes:
            notes.append("Resume keywords aligned to the target job description.")
        merged["optimization_notes"] = notes

    if not merged.get("added_keywords"):
        new_skills = [s for s in ai_tech if s.lower() not in
                       {x.lower() for x in orig_tech}]
        merged["added_keywords"] = new_skills[:12]

    return merged


def _ats_score_from_dict(opt_res: dict) -> int:
    """Compute keyword ATS score directly from an optimised resume dict."""
    text = " ".join([
        opt_res.get("name",""),
        opt_res.get("email",""),
        opt_res.get("phone",""),
        opt_res.get("summary",""),
        " ".join(opt_res.get("technical_skills",[])),
        " ".join(opt_res.get("tools",[])),
        " ".join(opt_res.get("frameworks",[])),
        " ".join(opt_res.get("soft_skills",[])),
        " ".join(e.get("title","") + " " + e.get("company","") + " " +
                 " ".join(e.get("achievements",[])) for e in opt_res.get("experience",[])),
        " ".join(e.get("degree","") + " " + e.get("institution","")
                 for e in opt_res.get("education",[])),
    ])
    word_count = len(text.split())

    from src.fallback_extractor import _TECH
    kw_count = sum(1 for kw in _TECH if kw in text.lower())

    checks = {
        "contact_info":   bool(opt_res.get("email") and opt_res.get("phone")),
        "summary":        bool(opt_res.get("summary") and len(opt_res.get("summary","")) > 30),
        "skills_section": len(opt_res.get("technical_skills",[])) > 0,
        "experience":     len(opt_res.get("experience",[])) > 0,
        "education":      len(opt_res.get("education",[])) > 0,
        "keywords":       kw_count >= 10,
        "length":         400 <= word_count <= 1200,
    }
    pts = {"contact_info":20,"summary":15,"skills_section":15,
           "experience":20,"education":10,"keywords":10,"length":10}
    return sum(pts[k] for k, v in checks.items() if v)


def _render_opt_resume(opt_res: dict, original_ats: int, job_title: str,
                       company: str, jurl: str, key_prefix: str):
    """Render full optimised resume preview with before/after ATS score and downloads."""
    opt_res = _normalize_resume(_details().apply_to(opt_res))
    opt_ats = _ats_score_from_dict(opt_res)

    # ── Before / After ATS score ──────────────────────────────────────────────
    st.markdown("#### ATS Score")
    s1, s2, s3 = st.columns(3)
    s1.metric("Before", f"{original_ats}/100")
    delta = opt_ats - original_ats
    s2.metric("After optimisation", f"{opt_ats}/100",
              delta=f"+{delta}" if delta >= 0 else str(delta))
    s3.metric("Target job", job_title or "—")

    st.divider()

    # ── Full resume preview (paper-resume style) ─────────────────────────────
    st.markdown("#### Optimised Resume Preview")
    _render_resume_viewer(opt_res, key_prefix=key_prefix)
    st.divider()

    # ── What changed ─────────────────────────────────────────────────────────
    if opt_res.get("optimization_notes") or opt_res.get("added_keywords"):
        st.markdown("#### What Was Changed")
        if opt_res.get("optimization_notes"):
            for n in opt_res["optimization_notes"][:8]:
                st.markdown(f"✓ {n}")
        if opt_res.get("added_keywords"):
            st.markdown(
                "**Keywords added:** "
                + " ".join(f'<span class="badge badge-green">{k}</span>'
                           for k in opt_res["added_keywords"][:12]),
                unsafe_allow_html=True)
        st.divider()

    # ── Download buttons ──────────────────────────────────────────────────────
    st.markdown("#### Download")
    dc, dd = st.columns(2)
    safe_co = (company or "job").replace(" ","_")[:14]

    with dc:
        try:
            from src.resume_generator import ResumeGenerator
            st.download_button("⬇ Download PDF", ResumeGenerator().pdf_bytes(opt_res),
                               f"resume_{safe_co}.pdf", "application/pdf",
                               key=f"{key_prefix}_pdf",
                               width="stretch", type="primary")
        except Exception as e:
            st.error(f"PDF error: {e}")

    with dd:
        try:
            from src.resume_generator import ResumeGenerator
            st.download_button("⬇ Download Markdown",
                               ResumeGenerator().markdown_text(opt_res),
                               f"resume_{safe_co}.md", "text/markdown",
                               key=f"{key_prefix}_md",
                               width="stretch")
        except Exception as e:
            st.error(f"Markdown error: {e}")

    if jurl:
        st.link_button("🚀 Apply Now with This Resume →", jurl,
                       width="stretch")


# AI clients are cached per session only, so one visitor's key is never held
# for, or shared with, another.
def _session_cached(name: str, key: tuple, build):
    cache = st.session_state.setdefault("_ai_cache", {})
    if (name, key) not in cache:
        cache[(name, key)] = build()
    return cache[(name, key)]


def _get_ai_client(provider: str, google_key: str, anthropic_key: str):
    from src.ai_client import AIClient
    return _session_cached("client", (provider, google_key, anthropic_key),
                           lambda: AIClient.from_keys(
                               provider=provider, google_key=google_key,
                               anthropic_key=anthropic_key))


def _get_extractor(provider: str, google_key: str, anthropic_key: str):
    from src.skills_extractor import SkillsExtractor
    return SkillsExtractor(client=_get_ai_client(provider, google_key, anthropic_key))


def _get_optimizer(provider: str, google_key: str, anthropic_key: str):
    from src.ats_optimizer import ATSOptimizer
    return ATSOptimizer(client=_get_ai_client(provider, google_key, anthropic_key))


def _details() -> ud.UserDetails:
    """What the person typed in "Your details" (session memory only)."""
    get = st.session_state.get
    return ud.UserDetails(
        name=get("d_name", ""), email=get("d_email", ""), phone=get("d_phone", ""),
        city=get("d_city", ""), country=get("d_country") or "",
        linkedin_url=get("d_linkedin", ""),
        authorized_countries=tuple(get("d_authorized", [])),
        citizenships=tuple(get("d_citizenships", [])),
        needs_sponsorship=get("d_sponsorship", ud.NOT_SET),
        clearance=get("d_clearance", ud.NOT_SET),
        disability=get("d_disability", ud.NOT_SET),
        veteran=get("d_veteran", ud.NOT_SET),
        gender=get("d_gender", ud.NOT_SET),
        ethnicity=get("d_ethnicity", ud.NOT_SET),
    )


def _render_details_form() -> None:
    with st.expander("👤 Your details (kept only in this browser session)"):
        st.caption(
            "Used to show and build your resume and, for auto-apply, to fill forms. "
            "Nothing here is saved to disk or logged, and it is gone when you close "
            "the tab. Fields you leave blank come from the resume you upload.")
        a, b = st.columns(2)
        a.text_input("Full name", key="d_name")
        b.text_input("Email", key="d_email")
        a.text_input("Phone", key="d_phone")
        b.text_input("LinkedIn URL (optional)", key="d_linkedin")
        a.text_input("City", key="d_city")
        b.selectbox("Country", [""] + ud.COUNTRIES, key="d_country")
        st.markdown("**Work authorisation and self-identification**")
        st.caption(
            "Application forms get these answers only if you set them here. Anything "
            "left “not set” is left blank and the application is handed back to you.")
        a, b = st.columns(2)
        a.multiselect("Authorized to work in", ud.COUNTRIES, key="d_authorized")
        b.multiselect("Citizen of", ud.COUNTRIES, key="d_citizenships")
        a.selectbox("Needs visa sponsorship", ud.YES_NO, key="d_sponsorship")
        b.selectbox("Security clearance held", ud.CLEARANCE_LEVELS, key="d_clearance")
        a.selectbox("Disability", ud.YES_NO_DECLINE, key="d_disability")
        b.selectbox("Protected veteran", ud.YES_NO_DECLINE, key="d_veteran")
        a.selectbox("Gender", ud.GENDERS, key="d_gender")
        b.selectbox("Race / ethnicity", ud.ETHNICITIES, key="d_ethnicity")


# ── Session state ─────────────────────────────────────────────────────────────
for k, v in {
    "resume_text": None, "resume_data": None, "ai_used": False,
    "jobs": None, "ranked_jobs": None, "ranked_jobs_all": None, "top_optimized": None,
    "per_job_opt": {}, "apply_queue": [], "apply_board": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### ⚙️ AI Provider")
    if DEMO:
        ai_provider, anthropic_key = "gemini", ""
        google_key = clean_key(st.text_input(
            "Your Gemini API key (optional)", type="password", key="d_api_key",
            help="Used only in this session; never saved or logged. "
                 "Matching and scoring work without it."))
        if google_key:
            st.caption("With a key, your resume text is sent to Google Gemini.")
    else:
        ai_provider = st.selectbox(
            "Provider",
            options=["gemini", "anthropic"],
            index=0 if os.getenv("AI_PROVIDER", "gemini") == "gemini" else 1,
            format_func=lambda p: {"gemini": "Google Gemini (FREE)",
                                    "anthropic": "Anthropic Claude (Paid)"}[p],
        )
        if ai_provider == "gemini":
            google_key    = clean_key(st.text_input(
                "Google API Key", value=clean_key(os.getenv("GOOGLE_API_KEY")),
                type="password", help="Free at aistudio.google.com"))
            anthropic_key = ""
            if google_key:
                st.caption("Model: " + os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
        else:
            anthropic_key = clean_key(st.text_input(
                "Anthropic API Key", value=clean_key(os.getenv("ANTHROPIC_API_KEY")),
                type="password"))
            google_key = ""
            if anthropic_key:
                st.caption("Model: " + os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"))

    st.divider()
    st.markdown("### 🔍 Job Search")
    job_title    = st.text_input("Job Title to Search",
                                  placeholder="e.g. Software Engineer, Data Scientist",
                                  help="Job portals are searched for this title. "
                                       "Leave blank to search by resume skills only.")
    if DEMO:
        location, num_jobs, job_sources = "", 100, []
        st.caption("Demo: jobs are a bundled list of fictional sample postings. "
                   "No job site is contacted.")
    else:
        location     = st.text_input("Location", value=os.getenv("DEFAULT_LOCATION","United States"))
        num_jobs     = st.slider("Max Jobs to Fetch", 10, 100, 50, 10)
        _SOURCE_OPTIONS = [
            "LinkedIn",                          # works
            "Instahyre",                          # works (API)
            "Indeed (Cloudflare-blocked)",        # 403 always
            "Glassdoor (Cloudflare-blocked)",     # 403 always
        ]
        _picked = st.multiselect(
            "Job Portals",
            options=_SOURCE_OPTIONS,
            default=["LinkedIn", "Instahyre"],
            help="LinkedIn + Instahyre return real results. "
                 "Indeed and Glassdoor put their search behind Cloudflare's "
                 "JS challenge — direct HTTP requests get 403. "
                 "They're listed for transparency; selecting them adds "
                 "near-zero results.",
        )
        # Strip the parenthetical disclaimer for downstream code
        job_sources = [s.split(" (")[0] for s in _picked]
        if any("Cloudflare" in s for s in _picked):
            st.caption("⚠ Indeed / Glassdoor will return 0 — Cloudflare blocks scraping. "
                       "Use LinkedIn + Instahyre for real results.")
    min_match_pct= st.slider("Min Skill Match %", 0, 90, 25, 5,
                              help="Only show jobs where ≥ this % of required skills match your resume. "
                                   "In keyword (no-AI) mode scores rarely exceed 50% — "
                                   "use 20-30% for realistic results.")
    days_filter  = st.number_input(
                        "Posted Within (days)", min_value=1, max_value=365,
                        value=30, step=1,
                        help="Show only jobs posted within this many days (1 = last 24 h)")
    optimize_top = st.slider("Auto-optimise Top N Jobs", 1, 5, 3)

    li_email, li_password, headless = "", "", False
    if not DEMO:
        st.divider()
        env_email    = os.getenv("LINKEDIN_EMAIL", "")
        env_password = os.getenv("LINKEDIN_PASSWORD", "")
        with st.expander(
            "🤖 Enable Auto-Apply (optional)",
            expanded=bool(env_email and env_password),
        ):
            st.caption(
                "Auto-Apply signs in to LinkedIn in a Chrome window to fill Easy "
                "Apply forms on your behalf. Leave blank to use the app without it — "
                "job search, matching, and resume optimisation all work without logging in. "
                "Automating LinkedIn is against its terms; use it at your own risk."
            )
            li_email    = st.text_input("LinkedIn Email",    value=env_email)
            li_password = st.text_input("LinkedIn Password", value=env_password,
                                         type="password")
            headless    = st.checkbox("Headless browser", value=False)
    st.divider()
    st.caption(f"Scholar-Bot v1.0 · {'Gemini (free)' if ai_provider=='gemini' else 'Claude'}")

has_ai = _ai_available(ai_provider, google_key, anthropic_key)
auto_apply_enabled = bool(li_email and li_password) and not DEMO

# ── Header ────────────────────────────────────────────────────────────────────
st.markdown(
    '<div class="main-header">🎓 Scholar-Bot</div>'
    '<div class="sub-header">AI resume optimizer · LinkedIn job matcher · Auto-apply</div>',
    unsafe_allow_html=True,
)

if DEMO:
    st.info(
        "**Demo mode.** Jobs are fictional samples, no job site is contacted and "
        "auto-apply is off. Your upload is processed in memory. "
        "Try the sample resume or upload your own.")

if not has_ai and not DEMO:
    st.markdown(
        '<div class="warn-box">⚠️ <b>No API key set.</b> Running in <b>keyword-match mode</b> — '
        'jobs will still be fetched and matched, but AI-powered resume optimisation is disabled. '
        'Add a free Google API key at <a href="https://aistudio.google.com" target="_blank">'
        'aistudio.google.com</a> to unlock full features.</div>',
        unsafe_allow_html=True,
    )

tab_upload, tab_jobs, tab_resume, tab_apply, tab_report = st.tabs([
    "📄 Upload Resume", "💼 Job Matches", "✏️ Optimized Resumes",
    "🚀 Auto Apply", "📊 Report",
])


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1 — Upload & Pipeline
# ═══════════════════════════════════════════════════════════════════════════════
with tab_upload:
    _render_details_form()
    st.markdown("#### Upload your resume")
    uploaded = st.file_uploader(
        "Drag & drop (.pdf .jpg .jpeg .png .svg)",
        type=["pdf","jpg","jpeg","png","svg"],
    )

    c1, c2 = st.columns(2)
    run_full     = c1.button("🚀 Find Jobs + Optimise Resume",
                             type="primary", disabled=not uploaded,
                             width="stretch")
    run_analysis = c2.button("🔬 Analyse Resume Only",
                             disabled=not uploaded, width="stretch")

    run_sample = DEMO and st.button("📎 Try the sample resume (fictional)",
                                    width="stretch")

    if not uploaded and not run_sample and not st.session_state.resume_data:
        st.info("Upload a resume file above to get started.")

    if run_sample or ((run_full or run_analysis) and uploaded):
        if run_sample:
            data, ext_, run_full = demo.SAMPLE_RESUME.read_bytes(), ".pdf", True
        else:
            data, ext_ = uploaded.getvalue(), Path(uploaded.name).suffix

        # Results from a previous resume must not be shown or applied with.
        st.session_state.update(resume_data=None, ranked_jobs=None, ranked_jobs_all=None,
                                top_optimized=None, per_job_opt={}, apply_queue=[])
        # ── Step 1: Parse ────────────────────────────────────────────────
        with st.status("Parsing resume…", expanded=True) as s:
            from src.resume_parser import ResumeParseError, ResumeParser
            try:
                text = ResumeParser().parse_bytes(data, ext_)
            except ResumeParseError as e:
                s.update(label="Could not read this file", state="error")
                st.error(str(e))
                st.stop()
            if not text.strip():
                st.error("No text found. Try a clearer scan or PDF.")
                st.stop()
            st.session_state.resume_text = text
            s.update(label=f"Parsed ({len(text):,} chars)", state="complete")

        # ── Step 2: Extract skills ───────────────────────────────────────
        if has_ai:
            with st.status("Extracting skills with AI…", expanded=True) as s:
                try:
                    ext = _get_extractor(ai_provider, google_key, anthropic_key)
                    rd  = ext.extract_from_resume(text)
                except Exception as e:
                    st.warning(f"AI extraction failed — switching to keyword mode. ({e})")
                    rd = {}

                # Empty dict = AI returned nothing parseable. Fall back so
                # the rest of the pipeline doesn't run on zero skills.
                skill_count = len(rd.get("technical_skills", []) or []) \
                            + len(rd.get("tools", []) or []) \
                            + len(rd.get("frameworks", []) or [])
                if skill_count == 0:
                    st.warning(
                        "AI extraction returned no skills (likely a truncated "
                        "JSON response). Falling back to keyword extraction."
                    )
                    from src.fallback_extractor import extract_resume
                    rd = extract_resume(text)
                    st.session_state.ai_used = False
                    s.update(label="Keyword extraction (AI fallback)", state="complete")
                else:
                    st.session_state.ai_used = True
                    s.update(label=f"AI extracted {skill_count} skills",
                             state="complete")
        else:
            with st.status("Extracting skills (keyword mode)…", expanded=True) as s:
                from src.fallback_extractor import extract_resume
                rd = extract_resume(text)
                st.session_state.ai_used = False
                s.update(label="Keyword extraction complete", state="complete")

        st.session_state.resume_data = _normalize_resume(rd)
        rd = st.session_state.resume_data

        # ── ATS audit (always runs after extraction) ─────────────────────
        with st.status("Running ATS audit…", expanded=True) as s:
            ats = _ats_audit(text, rd, has_ai,
                             ai_provider, google_key, anthropic_key)
            st.session_state["ats_audit"] = ats
            s.update(label=f"ATS score: {ats['score']}/100", state="complete")

        if run_analysis:
            st.success("Resume analysed. Review the ATS audit below.")

        if run_full:
            # ── Step 3: LinkedIn ─────────────────────────────────────────
            skills = (rd.get("technical_skills",[]) + rd.get("tools",[])
                      + rd.get("frameworks",[]))

            # Build search keywords: job title first, then top skills
            if job_title.strip():
                search_keywords = [job_title.strip()] + skills[:5]
                search_label    = f'"{job_title.strip()}"'
            else:
                search_keywords = skills[:10]
                search_label    = "resume skills"

            # Refuse to search with an empty query — LinkedIn will happily
            # return a pile of unrelated jobs otherwise.
            if not DEMO and not any(k.strip() for k in search_keywords):
                st.error(
                    "No search terms available — the resume extractor returned no "
                    "skills and no **Job Title** was entered. Add a job title in "
                    "the sidebar and click **Find Jobs** again."
                )
                st.stop()

            src_label = ("sample postings" if DEMO
                         else " + ".join(job_sources) or "LinkedIn")
            with st.status(
                f"Searching {src_label} for {search_label}…",
                expanded=True
            ) as s:
                if DEMO:
                    jobs = demo.sample_jobs(job_title, int(days_filter))
                else:
                    from src.pipeline import fetch_jobs as _fetch_jobs
                    jobs = _fetch_jobs(
                        job_title=job_title,
                        location=location,
                        num_jobs=num_jobs,
                        days=int(days_filter),
                        fallback_keywords=search_keywords,
                        sources=job_sources or ["LinkedIn"],
                    )
                st.session_state.jobs = jobs
                by_src = {}
                for j in jobs:
                    by_src[j.get("source","?")] = by_src.get(j.get("source","?"), 0) + 1
                breakdown = "  ·  ".join(f"{src}: {n}" for src, n in by_src.items())
                s.update(label=f"Found {len(jobs)} jobs  ·  {breakdown}",
                         state="complete")

            if not jobs and DEMO:
                st.warning("No sample posting matches that title and date range. "
                           "Clear the Job Title or widen “Posted Within”.")
                st.stop()

            if not jobs:
                sources_str = ", ".join(job_sources or ["LinkedIn"])
                st.warning(
                    f"No jobs returned from any selected portal "
                    f"({sources_str}). Common causes:\n\n"
                    f"• **Indeed / Glassdoor** block direct scraping with "
                    f"Cloudflare — they return 403. Try LinkedIn + Instahyre.\n"
                    f"• **Rate limiting** — wait a few minutes and retry.\n"
                    f"• **Title too narrow** — broaden the Job Title.\n"
                    f"• **Location** — try a wider region (e.g. 'United States')."
                )
                st.stop()

            # ── Step 4: Score ────────────────────────────────────────────
            with st.status("Scoring job matches…", expanded=True) as s:
                ranked, prog = [], st.progress(0)
                jobs_with_desc = [j for j in jobs if j.get("description")]

                for i, job in enumerate(jobs_with_desc):
                    if has_ai and st.session_state.ai_used:
                        try:
                            ext   = _get_extractor(ai_provider, google_key, anthropic_key)
                            reqs  = ext.extract_from_job(job["description"],
                                                         job.get("title",""))
                            analy = ext.calculate_match_score(rd, reqs)
                        except Exception:
                            from src.fallback_extractor import extract_job, score_match
                            reqs  = extract_job(job["description"], job.get("title",""))
                            analy = score_match(rd, reqs)
                    else:
                        from src.fallback_extractor import extract_job, score_match
                        reqs  = extract_job(job["description"], job.get("title",""))
                        analy = score_match(rd, reqs)

                    ranked.append({"job": job, "job_requirements": reqs,
                                   "match_analysis": analy,
                                   "match_score": analy.get("score", 0),
                                   "is_fallback": analy.get("_fallback", False)})
                    prog.progress((i+1) / max(len(jobs_with_desc), 1))

                ranked.sort(
                    key=lambda x: (
                        x["job"].get("posted_date") or datetime.min,
                        x.get("match_score", 0),
                    ), reverse=True)

                # ── Apply minimum skill-match filter ──────────────────────
                before_filter = len(ranked)
                above = [r for r in ranked if r["match_score"] >= min_match_pct]
                filtered_out = before_filter - len(above)

                # Save BOTH lists so the UI can offer a "show all" toggle
                st.session_state.ranked_jobs_all = ranked
                st.session_state.ranked_jobs     = above

                if not above and ranked:
                    # All jobs filtered out — keep the full list visible so
                    # the user can see what came back and lower the slider.
                    best = max(r["match_score"] for r in ranked)
                    st.session_state.ranked_jobs = ranked
                    s.update(
                        label=(f"Found {before_filter} jobs but ALL are below "
                                f"your {min_match_pct}% threshold (best match: "
                                f"{best:.0f}%). Showing them anyway — lower the "
                                f"slider in the sidebar to filter."),
                        state="complete")
                else:
                    label = (f"Showing {len(above)} jobs ≥{min_match_pct}% match"
                             + (f"  ·  {filtered_out} below threshold hidden"
                                if filtered_out else ""))
                    s.update(label=label, state="complete")

            # ── Step 5: Bulk optimise top N (AI only) ────────────────────
            if has_ai and st.session_state.ai_used:
                with st.status(f"Optimising resumes for top {optimize_top} jobs…",
                               expanded=True) as s:
                    try:
                        opt = _get_optimizer(ai_provider, google_key, anthropic_key)
                        top = opt.bulk_optimize(rd, ranked, top_n=optimize_top)
                        st.session_state.top_optimized = top

                        s.update(label=f"Optimised {len(top)} resumes", state="complete")
                    except Exception as e:
                        st.warning(f"AI optimisation skipped (quota): {e}")
                        s.update(label="Optimisation skipped — use per-job button below",
                                 state="error")
            else:
                st.info(
                    "AI optimisation not available. Use the **Optimize for this job** "
                    "button on any job card in the **Job Matches** tab."
                )

        if run_full:
            st.success("Done! Check the **Job Matches** tab.")

    # ── Resume snapshot ───────────────────────────────────────────────────────
    if st.session_state.resume_data:
        rd  = _details().apply_to(st.session_state.resume_data)
        ats = st.session_state.get("ats_audit") or {}
        st.divider()
        st.markdown("#### Parsed Resume"
                    + (" *(keyword mode)*" if rd.get("_fallback") else ""))

        # Compact summary metrics — quick stats above the resume viewer
        c1, c2, c3 = st.columns(3)
        c1.metric("Roles",        len(rd.get("experience", [])))
        c2.metric("Years exp",    f"{rd.get('experience_years','?')} yrs")
        c3.metric("Skills",       len(rd.get("technical_skills", []) or []))

        # Render the parsed resume in proper resume-viewer layout
        _render_resume_viewer(rd, key_prefix="snapshot")

        # ── ATS Score panel ───────────────────────────────────────────────────
        if ats:
            st.divider()
            ats_score = ats.get("score", 0)
            ats_mode  = ats.get("mode","keyword")

            # Score gauge
            col_gauge, col_details = st.columns([1, 2])
            with col_gauge:
                colour = ("#155724" if ats_score>=80
                          else "#856404" if ats_score>=60
                          else "#721c24")
                st.markdown(
                    f"""<div style="text-align:center;background:{'#d4edda' if ats_score>=80
                         else '#fff3cd' if ats_score>=60 else '#f8d7da'};
                         border-radius:16px;padding:1.5rem 1rem">
                    <div style="font-size:3.5rem;font-weight:800;color:{colour};
                                line-height:1">{ats_score}</div>
                    <div style="font-size:1rem;color:{colour};font-weight:600">/ 100</div>
                    <div style="font-size:.8rem;color:#555;margin-top:.3rem">
                        ATS Score {'(AI)' if ats_mode=='ai' else '(keyword)'}</div>
                    </div>""",
                    unsafe_allow_html=True)

            with col_details:
                # What passes
                if ats.get("passed"):
                    st.markdown("**✅ Passing checks**")
                    for p in ats["passed"]:
                        st.markdown(f"&nbsp;&nbsp;✓ {p}")

                # Keyword suggestions (always present)
                if ats.get("suggestions"):
                    st.markdown("**⚠️ Issues to fix**")
                    for s in ats["suggestions"]:
                        st.markdown(f"&nbsp;&nbsp;• {s}")

            # AI-powered deep suggestions
            if ats_mode == "ai":
                st.divider()
                tabs_ats = st.tabs(["🔝 Top Fixes", "📝 Bullet Rewrites",
                                    "🔑 Missing Keywords", "🎨 Format Issues"])

                with tabs_ats[0]:
                    if ats.get("ai_suggestions"):
                        for i, tip in enumerate(ats["ai_suggestions"], 1):
                            st.markdown(f"**{i}.** {tip}")
                    else:
                        st.info("No critical improvements found.")
                    if ats.get("summary_suggestion"):
                        st.markdown("**Suggested Summary:**")
                        st.success(ats["summary_suggestion"])

                with tabs_ats[1]:
                    bullets = ats.get("weak_bullets",[])
                    if bullets:
                        for b in bullets[:8]:
                            if "→" in b:
                                orig, new = b.split("→", 1)
                                st.markdown(f"❌ *{orig.strip()}*")
                                st.markdown(f"✅ **{new.strip()}**")
                                st.divider()
                            else:
                                st.markdown(f"• {b}")
                    else:
                        st.info("Bullet points look good.")

                with tabs_ats[2]:
                    gaps = ats.get("keyword_gaps",[])
                    if gaps:
                        st.markdown(
                            " ".join(f'<span class="badge badge-red">{k}</span>'
                                     for k in gaps),
                            unsafe_allow_html=True)
                        st.caption("Add these keywords (where truthful) to pass ATS filters.")
                    else:
                        st.info("Good keyword coverage.")

                with tabs_ats[3]:
                    issues = ats.get("format_issues",[]) + ats.get("missing_sections",[])
                    if issues:
                        for iss in issues:
                            st.markdown(f"• {iss}")
                    else:
                        st.success("No formatting issues found.")
            else:
                st.caption(
                    "Add a free Gemini API key in the sidebar for AI-powered bullet rewrites, "
                    "keyword gap analysis, and detailed format checks."
                )


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — Job Matches
# ═══════════════════════════════════════════════════════════════════════════════
with tab_jobs:
    if not st.session_state.ranked_jobs:
        st.info("Run the pipeline from **Upload Resume** to see job matches.")
    else:
        ranked = st.session_state.ranked_jobs
        rd     = st.session_state.resume_data or {}

        # Available sources in the current result set (for the filter)
        srcs_in_results = sorted({(r["job"].get("source") or "LinkedIn")
                                   for r in ranked})
        c1,c2,c3,c4 = st.columns([1,1,1.4,2])
        min_score = c1.slider("Min Match %", 0, 100, 0, key="minscore")
        show_n    = c2.selectbox("Show", [10,25,50,100], index=1, key="shown")
        src_filter= c3.multiselect("Source", srcs_in_results,
                                     default=srcs_in_results, key="src_f")
        search_q  = c4.text_input("Filter title / company", "", key="srch")

        filtered = [
            r for r in ranked
            if r["match_score"] >= min_score
            and (r["job"].get("source") or "LinkedIn") in src_filter
            and (not search_q
                 or search_q.lower() in r["job"].get("title","").lower()
                 or search_q.lower() in r["job"].get("company","").lower())
        ][:show_n]

        if filtered:
            avg = sum(r["match_score"] for r in filtered) / len(filtered)
            m1,m2,m3 = st.columns(3)
            m1.metric("Jobs found", len(ranked))
            m2.metric("Avg match",  f"{avg:.1f}%")
            m3.metric("Best match", f"{max(r['match_score'] for r in filtered):.1f}%")

        if any(r.get("is_fallback") for r in filtered):
            st.markdown(
                '<div class="warn-box">Scores are <b>keyword-based</b> (no AI). '
                'Add a free Gemini key in the sidebar for deeper analysis.</div>',
                unsafe_allow_html=True)

        st.divider()

        for idx, r in enumerate(filtered):
            job      = r["job"]
            analysis = r["match_analysis"]
            score    = r["match_score"]
            fb       = r.get("is_fallback", False)
            jid      = job_key(job)
            jurl     = job.get("url","")

            title    = job.get("title")   or "Unknown Position"
            company  = job.get("company") or "Unknown Company"
            location = job.get("location") or "Location N/A"
            posted   = fmt_date(job.get("posted_date"))
            source   = job.get("source")   or "LinkedIn"

            # Source badge colours (LinkedIn blue, Indeed dark blue, Glassdoor green, Instahyre orange)
            _SRC_COLOURS = {
                "LinkedIn":  ("#0a66c2", "#fff"),
                "Indeed":    ("#003a9b", "#fff"),
                "Glassdoor": ("#0caa41", "#fff"),
                "Instahyre": ("#ed5a2d", "#fff"),
            }
            sbg, sfg = _SRC_COLOURS.get(source, ("#6c757d", "#fff"))
            source_badge = (
                f'<span style="display:inline-block;padding:2px 10px;'
                f'border-radius:14px;font-size:.7rem;font-weight:700;'
                f'background:{sbg};color:{sfg};margin-left:6px">'
                f'{source}</span>'
            )

            # ── Job card (native container — theme-safe) ──────────────────────
            with st.container(border=True):
                # Row 1: title + source + score badge
                h_col, b_col = st.columns([5, 1])
                with h_col:
                    st.markdown(f"### {html.escape(title)} {source_badge}",
                                unsafe_allow_html=True)
                with b_col:
                    st.markdown(score_badge(score, fb), unsafe_allow_html=True)

                # Row 2: company | location | date
                st.markdown(
                    f"🏢 **{company}**&ensp;|&ensp;"
                    f"📍 {location}&ensp;|&ensp;"
                    f"📅 {posted}"
                )

                # ── Action buttons ────────────────────────────────────────────
                ba, bb, bc = st.columns([2, 2, 1])

                if jurl:
                    ba.link_button(f"🔗 Apply Now on {source}", jurl,
                                   width="stretch")
                else:
                    ba.button("Sample posting" if DEMO else "🔗 Apply Now", disabled=True,
                              key=f"apply_dis_{jid}", width="stretch")

                opt_clicked = bb.button(
                    "🎯 Upgrade CV with these Job Skills",
                    key=f"opt_{jid}",
                    width="stretch",
                    disabled=not has_ai,
                    help="Requires a Gemini or Anthropic API key" if not has_ai else "",
                )

                in_queue = any(job_key(j) == jid
                               for j in st.session_state.apply_queue)
                if not DEMO and bc.button("➕ Queue" if not in_queue else "✅ Queued",
                             key=f"q_{jid}", disabled=in_queue,
                             width="stretch"):
                    st.session_state.apply_queue.append(job)
                    st.rerun()

                # ── Expandable sections ───────────────────────────────────────
                desc_text = job.get("description", "").strip()
                with st.expander("📋 Job Description"):
                    if desc_text:
                        st.text(desc_text[:3000] + ("…" if len(desc_text) > 3000 else ""))
                    else:
                        st.info("Full description not fetched — click Apply to view on LinkedIn.")

                with st.expander("🔍 Skills Gap"):
                    ca, cb = st.columns(2)
                    with ca:
                        st.markdown("**Matching skills**")
                        matched = analysis.get("matched_required", [])
                        if matched:
                            st.markdown(
                                " ".join(
                                    f'<span class="badge badge-green">{html.escape(s)}</span>'
                                    for s in matched),
                                unsafe_allow_html=True)
                        else:
                            st.caption("None detected")
                    with cb:
                        st.markdown("**Missing skills**")
                        missing = analysis.get("missing_required", [])
                        if missing:
                            st.markdown(
                                " ".join(
                                    f'<span class="badge badge-red">{html.escape(s)}</span>'
                                    for s in missing),
                                unsafe_allow_html=True)
                        else:
                            st.caption("None — great match!")

                # ── Per-job optimisation ──────────────────────────────────────
                if opt_clicked:
                    with st.spinner(
                        f"Optimising resume for {title} @ {company}…"
                    ):
                        try:
                            opt = _get_optimizer(ai_provider, google_key, anthropic_key)
                            result = opt.optimize_resume(
                                rd, r["job_requirements"], r["match_analysis"])
                            st.session_state.per_job_opt[jid] = result
                            st.success("Optimised! Expand the section below to download.")
                        except Exception as e:
                            st.error(f"Optimisation failed: {e}")

                if jid in st.session_state.per_job_opt:
                    opt_res = st.session_state.per_job_opt[jid]
                    # Merge with original so nothing the AI dropped is lost
                    opt_res = _merge_optimized_with_original(
                        opt_res, st.session_state.resume_data or {})
                    with st.expander("📄 Optimised Resume — Full Preview & Download",
                                     expanded=True):
                        orig_ats = st.session_state.get("ats_audit", {}).get("score", 0)
                        _render_opt_resume(
                            opt_res, orig_ats, title, company,
                            jurl, key_prefix=f"pj_{jid}")

        # ── Bulk add to queue ─────────────────────────────────────────────────
        if filtered and not DEMO:
            st.divider()
            selections = []
            with st.expander("Select multiple jobs for Auto Apply"):
                for r in filtered[:20]:
                    job = r["job"]
                    label = (f"{job.get('title','?')} @ {job.get('company','?')} "
                             f"— {r['match_score']:.0f}%")
                    if st.checkbox(label, key=f"chk_{job_key(job)}"):
                        selections.append(job)
            if st.button("Add Selected to Apply Queue", type="primary",
                         disabled=not selections):
                existing = {job_key(j) for j in st.session_state.apply_queue}
                new = [j for j in selections if job_key(j) not in existing]
                st.session_state.apply_queue.extend(new)
                st.success(f"Added {len(new)} jobs → go to **Auto Apply** tab.")

        if filtered:
            # Export
            export = [{"rank":i+1,"title":r["job"].get("title"),
                       "company":r["job"].get("company"),
                       "location":r["job"].get("location"),
                       "posted_date":fmt_date(r["job"].get("posted_date")),
                       "match_score":r["match_score"],
                       "url":r["job"].get("url")}
                      for i,r in enumerate(filtered)]
            st.download_button("Download Job List (JSON)",
                               json.dumps(export, indent=2),
                               "scholar_bot_jobs.json", "application/json")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3 — Bulk Optimised Resumes
# ═══════════════════════════════════════════════════════════════════════════════
with tab_resume:
    if not st.session_state.top_optimized:
        st.info(
            "No bulk-optimised resumes yet. Run the full pipeline with an AI key, "
            "or use the **🎯 Upgrade CV with these Job Skills** button on any job card."
        )
    else:
        orig_ats = st.session_state.get("ats_audit", {}).get("score", 0)

        for i, item in enumerate(st.session_state.top_optimized, 1):
            job   = item["job"]
            opt   = item["optimized_resume"]
            score = item.get("match_score", 0)
            jtitle   = job.get("title","") or "Unknown Position"
            jcompany = job.get("company","") or "Unknown Company"

            with st.container(border=True):
                h1, h2 = st.columns([5, 1])
                with h1:
                    st.markdown(f"### {i}. {jtitle} — {jcompany}")
                with h2:
                    st.markdown(score_badge(score), unsafe_allow_html=True)

                opt_merged = _merge_optimized_with_original(
                    opt, st.session_state.resume_data or {})
                _render_opt_resume(
                    opt_merged, orig_ats, jtitle, jcompany,
                    job.get("url",""), key_prefix=f"bulk_{i}")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4 — Auto Apply
# ═══════════════════════════════════════════════════════════════════════════════
with tab_apply:
    st.markdown("### 🚀 Auto Apply")

    if DEMO:
        st.info(
            "**Auto-apply is off in this demo.** It drives a real browser on a real "
            "LinkedIn account, so it only runs on your own computer. There it fills "
            "each Easy Apply form from your details, stops at any question they don't "
            "answer, and submits only after you press Approve.")
    elif not auto_apply_enabled and not st.session_state.apply_board:
        st.info(
            "**Auto-Apply is optional and currently disabled.**\n\n"
            "This feature drives a real Chrome browser, signs in to LinkedIn with your "
            "email + password, and submits Easy Apply forms you approve. To enable it, "
            "open **🤖 Enable Auto-Apply (optional)** in the sidebar and fill in your "
            "LinkedIn credentials.\n\n"
            "Everything else in Scholar-Bot — job search, match scoring, resume "
            "optimisation, PDF/Markdown downloads — works without logging in."
        )
    else:
        st.caption(
            "Scholar-Bot fills each Easy Apply form from your resume and details, hands "
            "back any form with a question it can't answer, and submits only after you "
            "press Approve.")
        queue = st.session_state.apply_queue
        board = st.session_state.apply_board
        running = bool(board and board.running)

        if not queue:
            st.info("No jobs queued. Use the **➕ Queue** button on job cards in **Job Matches**.")
        else:
            st.markdown(f"**{len(queue)} job(s) in queue:**")
            to_remove = []
            for j in queue:
                c1, c2 = st.columns([5,1])
                c1.markdown(f"• **{j.get('title')}** @ {j.get('company')} — {j.get('location','')}")
                if c2.button("Remove", key=f"rm_{job_key(j)}", disabled=running):
                    to_remove.append(j)
            for j in to_remove:
                st.session_state.apply_queue.remove(j)
            if to_remove:
                st.rerun()

            st.divider()
            can_start = bool(st.session_state.resume_data) and auto_apply_enabled and not running
            if st.button("▶ Start Auto Apply", type="primary", disabled=not can_start):
                from src.auto_apply import AutoApply
                from src.resume_generator import ResumeGenerator

                details = _details()
                rd = details.apply_to(st.session_state.resume_data)
                optimised = {job_key(i["job"]): i["optimized_resume"]
                             for i in st.session_state.top_optimized or []}
                optimised.update(st.session_state.per_job_opt)
                pdfs = {}
                for j in queue:
                    if job_key(j) in optimised:
                        merged = _merge_optimized_with_original(
                            optimised[job_key(j)], st.session_state.resume_data)
                        pdfs[job_key(j)] = ResumeGenerator().pdf_bytes(
                            _normalize_resume(details.apply_to(merged)))

                board = ApprovalBoard(list(queue))
                bot = AutoApply(email=li_email, password=li_password, resume_data=rd,
                                details=details, board=board, headless=headless)
                st.session_state.apply_board = board
                apply_panel.start_run(bot, list(queue), pdfs)
                st.rerun()

        if st.session_state.apply_board:
            st.divider()
            st.markdown("#### Application Status")
            apply_panel.render_board(st.session_state.apply_board)


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5 — Report
# ═══════════════════════════════════════════════════════════════════════════════
with tab_report:
    if not st.session_state.ranked_jobs:
        st.info("Run the pipeline to generate the report.")
    else:
        ranked = st.session_state.ranked_jobs
        st.markdown(f"### Full Report — {len(ranked)} jobs")

        try:
            import pandas as pd
            scores = [r["match_score"] for r in ranked]
            buckets = {"Excellent (≥80%)": sum(1 for s in scores if s>=80),
                       "Good (60-79%)":    sum(1 for s in scores if 60<=s<80),
                       "Fair (40-59%)":    sum(1 for s in scores if 40<=s<60),
                       "Low (<40%)":       sum(1 for s in scores if s<40)}
            st.bar_chart(pd.DataFrame({"Category":list(buckets.keys()),
                                        "Count":list(buckets.values())}).set_index("Category"))

            rows = [{"#":i,"Title":r["job"].get("title",""),
                     "Company":r["job"].get("company",""),
                     "Location":r["job"].get("location",""),
                     "Posted":fmt_date(r["job"].get("posted_date")),
                     "Match %":f"{r['match_score']:.1f}",
                     "Mode":"AI" if not r.get("is_fallback") else "Keyword",
                     "Apply":r["job"].get("url","")}
                    for i,r in enumerate(ranked,1)]
            df = pd.DataFrame(rows)
            st.dataframe(df, width="stretch", hide_index=True)
            st.download_button("Download CSV", df.to_csv(index=False),
                               "scholar_bot_report.csv", "text/csv")
        except Exception as e:
            st.error(f"Table error: {e}")

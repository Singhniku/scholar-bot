#!/usr/bin/env python3
"""
Scholar-Bot: AI-powered resume optimizer + LinkedIn job matcher.

Usage:
  python main.py --resume path/to/resume.pdf --location "San Francisco, CA"
  python main.py --resume resume.jpg --location "New York" --jobs 30 --days 7
"""
import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from src import pipeline
from src.keys import clean_key
from src.resume_parser import ResumeParseError, ResumeParser

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Scholar-Bot: ATS resume optimizer + LinkedIn job matcher"
    )
    p.add_argument(
        "--resume", required=True,
        help="Path to resume file (.pdf, .jpg, .jpeg, .png, .svg)"
    )
    p.add_argument(
        "--location", default="United States",
        help="Job search location (default: United States)"
    )
    p.add_argument(
        "--jobs", type=int, default=50,
        help="Number of jobs to fetch from LinkedIn (default: 50)"
    )
    p.add_argument(
        "--days", type=int, default=30, choices=[1, 7, 30],
        help="Recency filter in days: 1, 7, or 30 (default: 30)"
    )
    p.add_argument(
        "--output-dir", default="./output",
        help="Directory for output files (default: ./output)"
    )
    p.add_argument(
        "--optimize-top", type=int, default=3,
        help="Generate ATS-optimized resume for top N matching jobs (default: 3)"
    )
    p.add_argument(
        "--no-linkedin", action="store_true",
        help="Skip LinkedIn scraping (only extract skills and show resume analysis)"
    )
    return p


def main(argv=None) -> int:
    """Exit codes: 0 ok, 1 unreadable resume or other failure, 2 bad input,
    3 network or API unreachable."""
    args = build_parser().parse_args(argv)

    resume_path = Path(args.resume)
    if not resume_path.is_file():
        logger.error(f"Resume file not found: {resume_path}")
        return 2
    if resume_path.suffix.lower() not in ResumeParser.SUPPORTED:
        logger.error(f"Unsupported file type. Use one of: {', '.join(sorted(ResumeParser.SUPPORTED))}")
        return 2

    provider = os.getenv("AI_PROVIDER", "gemini").lower()
    key_var = "GOOGLE_API_KEY" if provider == "gemini" else "ANTHROPIC_API_KEY"
    api_key = clean_key(os.getenv(key_var))

    # ── 1. Parse resume ──────────────────────────────────────────────────────
    logger.info("Step 1/5 — Parsing resume")
    try:
        resume_text = ResumeParser().parse(str(resume_path))
    except ResumeParseError as e:
        logger.error(str(e))
        return 1
    except Exception as e:
        logger.error(f"Could not read the resume ({type(e).__name__}). Is the file damaged?")
        return 1
    if not resume_text.strip():
        logger.error("No text could be extracted from the resume. Check file quality.")
        return 1

    # ── 2. Extract skills ────────────────────────────────────────────────────
    ai = None
    if api_key:
        try:
            from src.ai_client import AIClient
            ai = AIClient(provider=provider, api_key=api_key)
        except Exception as e:
            logger.warning(f"AI client unavailable ({type(e).__name__}); using keyword mode.")
    else:
        logger.warning(
            f"{key_var} is not set: keyword mode (analysis and matching only). "
            "Optimised resumes need a key; free at https://aistudio.google.com")

    logger.info(f"Step 2/5 — Extracting skills ({ai.provider_label if ai else 'keywords'})")
    resume_data = pipeline.extract_resume_skills(resume_text, ai_client=ai)
    if not any(resume_data.get(k) for k in ("technical_skills", "tools", "frameworks")):
        resume_data = pipeline.extract_resume_skills(resume_text)

    # LinkedIn profile URL is optional; when present it lands on the generated
    # resume contact line.
    linkedin_profile_url = os.getenv("LINKEDIN_PROFILE_URL", "").strip()
    if linkedin_profile_url:
        resume_data["linkedin_url"] = linkedin_profile_url

    skills = (
        resume_data.get("technical_skills", [])
        + resume_data.get("tools", [])
        + resume_data.get("frameworks", [])
    )
    logger.info(f"Found {len(skills)} skills")

    if args.no_linkedin:
        _print_resume_summary(resume_data)
        logger.info("Skipping LinkedIn (--no-linkedin). Done.")
        return 0

    # ── 3. Scrape LinkedIn ───────────────────────────────────────────────────
    logger.info(
        f"Step 3/5 — Searching LinkedIn for matching jobs "
        f"(location: {args.location}, days: {args.days}, max: {args.jobs})..."
    )
    if not skills:
        logger.error("No skills found in the resume, so there is nothing to search for.")
        return 1
    from src.linkedin_scraper import LinkedInScraper
    scraper = LinkedInScraper()
    jobs = scraper.search_jobs(
        keywords=skills[:10],
        location=args.location,
        num_jobs=args.jobs,
        days=args.days,
    )
    if not jobs and scraper.last_error:
        logger.error(f"Could not reach LinkedIn ({scraper.last_error}). "
                     "Check your connection and try again.")
        return 3
    logger.info(f"Retrieved {len(jobs)} jobs from LinkedIn")

    if not jobs:
        logger.warning("No jobs found. LinkedIn may be rate-limiting; try again later.")
        return 0

    # ── 4. Score & rank jobs ─────────────────────────────────────────────────
    logger.info("Step 4/5 — Scoring job matches against resume...")
    ranked_jobs = [s.to_dict() for s in
                   pipeline.match_resume_to_jobs(resume_data, jobs, ai_client=ai)]

    # Sort: primary = posting date desc, secondary = match score desc
    ranked_jobs.sort(
        key=lambda x: (
            x["job"].get("posted_date") or datetime.min,
            x.get("match_score", 0),
        ),
        reverse=True,
    )

    # ── 5. Optimize resume & generate output ─────────────────────────────────
    from src.resume_generator import ResumeGenerator
    generator = ResumeGenerator()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    exit_code, top_optimized = 0, []
    if ai:
        logger.info(f"Step 5/5 — Optimising resumes for the top {args.optimize_top} jobs...")
        from src.ats_optimizer import ATSOptimizer
        try:
            top_optimized = ATSOptimizer(client=ai).bulk_optimize(
                resume_data, ranked_jobs, top_n=args.optimize_top)
        except Exception as e:
            logger.error(f"The AI service could not be used ({type(e).__name__}); "
                         "writing the job report without optimised resumes.")
            exit_code = 3
    else:
        logger.info("Step 5/5 — Writing the job report (no API key, so no optimised resumes)")

    written = 0
    for i, item in enumerate(top_optimized, 1):
        job = item["job"]
        opt_resume = item["optimized_resume"]
        if not opt_resume:
            continue
        # ATSOptimizer returns a fresh JSON without fields outside its schema.
        if linkedin_profile_url:
            opt_resume["linkedin_url"] = linkedin_profile_url
        slug = "_".join(
            re.sub(r"[^A-Za-z0-9]+", "_", job.get(k, "") or k)[:20]
            for k in ("title", "company"))
        prefix = f"{ts}_{i}_{slug}"

        pdf_path = generator.generate_pdf(opt_resume, str(output_dir / f"{prefix}.pdf"))
        md_path = generator.generate_markdown(opt_resume, str(output_dir / f"{prefix}.md"))
        written += 1
        logger.info(f"  [{i}] {job['title']} @ {job['company']}")
        logger.info(f"       PDF  → {pdf_path}")
        logger.info(f"       MD   → {md_path}")

    # Job report
    report_path = generator.generate_job_report(
        ranked_jobs, str(output_dir / f"{ts}_job_report.md")
    )

    # JSON snapshot
    snapshot_path = output_dir / f"{ts}_analysis.json"
    with open(snapshot_path, "w") as f:
        snapshot = [
            {
                "rank": i,
                "title": r["job"].get("title"),
                "company": r["job"].get("company"),
                "location": r["job"].get("location"),
                "posted_date": (
                    r["job"]["posted_date"].isoformat()
                    if r["job"].get("posted_date")
                    else None
                ),
                "url": r["job"].get("url"),
                "match_score": r["match_score"],
                "missing_required": r["match_analysis"].get("missing_required", []),
                "matched_required": r["match_analysis"].get("matched_required", []),
            }
            for i, r in enumerate(ranked_jobs, 1)
        ]
        json.dump(snapshot, f, indent=2)

    # Console summary
    print("\n" + "=" * 70)
    print("SCHOLAR-BOT RESULTS")
    print("=" * 70)
    print(f"\nResume parsed: {resume_path}")
    print(f"Skills found:  {len(skills)}")
    print(f"Jobs fetched:  {len(jobs)}")
    print(f"Jobs scored:   {len(ranked_jobs)}")
    print(f"\n{'RANK':<5} {'SCORE':>6}  {'DATE':<12}  {'TITLE':<35}  COMPANY")
    print("-" * 80)
    for i, r in enumerate(ranked_jobs[:25], 1):
        job = r["job"]
        posted = job.get("posted_date")
        date_str = posted.strftime("%Y-%m-%d") if posted else "Unknown   "
        title = (job.get("title") or "")[:34]
        company = (job.get("company") or "")[:25]
        print(f"{i:<5} {r['match_score']:>5.1f}%  {date_str:<12}  {title:<35}  {company}")

    print(f"\nOutput directory: {output_dir.resolve()}")
    print(f"  • Job report:   {report_path}")
    print(f"  • Analysis JSON: {snapshot_path}")
    print(f"  • Optimized resumes: {written} PDF+MD files")
    print("=" * 70)
    return exit_code


def _print_resume_summary(resume_data: dict):
    print("\n" + "=" * 60)
    print("RESUME ANALYSIS")
    print("=" * 60)
    print(f"Name:      {resume_data.get('name', 'N/A')}")
    print(f"Title:     {resume_data.get('current_title', 'N/A')}")
    print(f"Location:  {resume_data.get('location', 'N/A')}")
    print(f"Experience:{resume_data.get('experience_years', 'N/A')} years")
    print(f"\nTechnical Skills ({len(resume_data.get('technical_skills', []))}):")
    print("  " + ", ".join(resume_data.get("technical_skills", [])[:15]))
    print(f"\nTools: {', '.join(resume_data.get('tools', [])[:10])}")
    print(f"Frameworks: {', '.join(resume_data.get('frameworks', [])[:10])}")
    print("=" * 60)


if __name__ == "__main__":
    sys.exit(main())

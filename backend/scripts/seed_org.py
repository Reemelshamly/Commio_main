"""Seed the organization cache with mock applications and jobs if empty.

Run with: ``python backend/scripts/seed_org.py``
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running as a standalone script
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from org import (
    create_job,
    list_jobs,
    list_applications,
    create_application,
    score_application,
)
from org.applications_store import applications_path


SAMPLE_CVS = [
    {
        "name": "Ahmed Mohamed",
        "email": "ahmed.mohamed@example.com",
        "phone": "+20 100 123 4567",
        "cv_summary": (
            "AI Engineer with 5 years experience in PyTorch, LLM fine-tuning, and RAG systems. "
            "Built multi-agent framework at previous role. Proficient in Python, FastAPI, "
            "and TypeScript. Led deployment of real-time inference pipelines with vLLM."
        ),
    },
    {
        "name": "Sarah Ali",
        "email": "sarah.ali@example.com",
        "phone": "+20 101 987 6543",
        "cv_summary": (
            "M.Sc. in Computer Science with 3 years experience in speech processing, "
            "Whisper model integration, and NLP pipelines. Strong background in PyTorch "
            "and real-time audio signal analysis."
        ),
    },
    {
        "name": "Omar Hassan",
        "email": "omar.hassan@example.com",
        "phone": "+20 102 333 4444",
        "cv_summary": (
            "Senior AI practitioner with 4 years deploying computer vision models in production. "
            "Experience with YOLO pose estimation, OpenCV, and MLOps. Proficient in FastAPI "
            "and Docker/Kubernetes deployment."
        ),
    },
    {
        "name": "Nour El-Din",
        "email": "nour.eldin@example.com",
        "phone": "+20 105 555 6666",
        "cv_summary": (
            "Machine learning specialist focused on real-time inference and OpenCV vision pipelines. "
            "3 years experience with PyTorch, TensorFlow, and model serving. Strong understanding "
            "of linear algebra and deep learning fundamentals."
        ),
    },
    {
        "name": "Khaled Ibrahim",
        "email": "khaled.ibrahim@example.com",
        "phone": "+20 109 888 7777",
        "cv_summary": (
            "Full-stack engineer with 6 years experience in Next.js, React, TypeScript, "
            "and Tailwind CSS. Built B2B SaaS dashboards with WebRTC streaming and real-time "
            "video integrations."
        ),
    },
    {
        "name": "Layla Osman",
        "email": "layla.osman@example.com",
        "phone": "+20 103 444 5555",
        "cv_summary": (
            "Product designer with 4 years B2B SaaS design experience. Figma mastery, "
            "design system scalability, and strong portfolio of enterprise hiring dashboards."
        ),
    },
]


def seed_jobs() -> None:
    if list_jobs():
        return
    create_job(
        title="AI Engineer",
        department="Engineering",
        location="Cairo, Egypt (Hybrid)",
        type="full_time",
        status="open",
        description=(
            "We are looking for an experienced AI Engineer to lead LLM pipeline development, "
            "multimodal agent architecture, and real-time audio/vision evaluation models."
        ),
        requirements=[
            "3+ years experience with PyTorch/TensorFlow",
            "Hands-on experience with LLM orchestration and RAG architectures",
            "Proficiency in Python and TypeScript/Next.js",
            "Strong understanding of ASR and computer vision fundamentals",
        ],
    )
    create_job(
        title="ML Engineer",
        department="AI Research",
        location="Remote",
        type="full_time",
        status="open",
        description=(
            "Seeking a Machine Learning Engineer to focus on real-time computer vision pose "
            "estimation, emotion detection, and audio speech signal analysis."
        ),
        requirements=[
            "Experience with OpenCV, YOLO pose models, and Whisper ASR",
            "Solid background in linear algebra and deep learning",
            "FastAPI / Python microservices production deployment",
        ],
    )
    create_job(
        title="Senior Frontend Engineer",
        department="Product",
        location="Cairo, Egypt",
        type="full_time",
        status="open",
        description=(
            "Lead the frontend development of Commio B2B SaaS dashboard using Next.js App "
            "Router, Tailwind CSS, and WebRTC streaming."
        ),
        requirements=[
            "5+ years with React and TypeScript",
            "Expertise in Next.js 14+, Tailwind CSS, and state management",
            "Experience with WebRTC media streams is a plus",
        ],
    )
    create_job(
        title="Product Designer (UI/UX)",
        department="Design",
        location="Remote",
        type="contract",
        status="open",
        description=(
            "Design intuitive enterprise hiring dashboards and candidate interview report workflows."
        ),
        requirements=[
            "3+ years B2B SaaS design experience",
            "Figma mastery",
            "Strong portfolio",
        ],
    )


def seed_applications() -> None:
    if list_applications():
        return
    jobs = list_jobs()
    # Distribute sample CVs across the first 3 jobs
    for i, cv in enumerate(SAMPLE_CVS[:5]):
        target_job = jobs[i % 3]
        create_application(
            job_id=target_job.id,
            candidate_name=cv["name"],
            email=cv["email"],
            phone=cv["phone"],
            cv_file_name=f"{cv['name'].replace(' ', '_')}_CV.pdf",
            cv_summary=cv["cv_summary"],
        )


def main() -> None:
    seed_jobs()
    seed_applications()

    # Score all applications
    jobs = list_jobs()
    for job in jobs:
        apps = list_applications(job_id=job.id)
        for app in apps:
            if app.compatibility_score is None:
                from org import score_application, update_application
                scored = score_application(app, job)
                update_application(scored.id, **{
                    "compatibility_score": scored.compatibility_score,
                    "match_percentage": scored.match_percentage,
                    "screening_notes": scored.screening_notes,
                    "skill_matches": scored.skill_matches,
                    "skill_gaps": scored.skill_gaps,
                    "experience_years": scored.experience_years,
                    "status": scored.status,
                })

    print("Seed complete.")
    print(f"  Jobs: {len(list_jobs())}")
    print(f"  Applications: {len(list_applications())}")
    for app in list_applications():
        print(f"    - {app.candidate_name} ({app.job_id}): score={app.compatibility_score}, status={app.status}")


if __name__ == "__main__":
    main()
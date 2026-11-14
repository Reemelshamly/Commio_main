"""Organization interview section: jobs, candidates, settings, and interview sessions.

This package mirrors ``agents/``: Pydantic models in ``models.py`` and file-backed
persistence in ``store.py``. The cache lives under ``.tips-cache/org/`` so it is
isolated from the Commio session cache and can be reset independently.

Evaluation engines:
- xray_engine: Layer ② evidence matrix (PROVEN | PARTIAL | UNKNOWN | CONTRADICTORY)
- proof_engine: Layer ③ challenge workflow (generate challenges, submit responses)
- calibration: Layer ④ process calibration (intent alignment, rubric SNR, question efficacy)

Portal:
- interview_link: Token service for candidate interview links
- recording: Candidate recording intake and processing
"""

from org.models import (
    Candidate,
    CandidateStage,
    EvaluationCriteria,
    EvaluationDefaults,
    InterviewSession,
    InterviewStatus,
    Job,
    JobStatus,
    JobStats,
    JobType,
    Member,
    OrgSettings,
    Role,
)
from org.store import (
    OrgStore,
    create_job,
    get_job,
    list_jobs,
    update_job,
    delete_job,
    create_candidate,
    get_candidate,
    list_candidates,
    update_candidate_stage,
    update_candidate_score,
    delete_candidate,
    get_settings,
    update_settings,
    add_member,
    remove_member,
    set_roles,
    set_evaluation_defaults,
    create_interview_session,
    get_interview_session,
    list_interview_sessions,
    update_interview_session,
    delete_interview_session,
    save_candidate_cv,
    get_candidate_cv_path,
)
from org.xray_engine import (
    XRayEvidenceItem,
    XRayReport,
    generate_xray_report,
    save_xray_report,
)
from org.proof_engine import (
    Challenge,
    ChallengeResult,
    generate_challenges,
    get_challenges,
    submit_challenge_response,
    get_decision_confidence,
)
from org.calibration import (
    CalibrationReport,
    IntentAlignment,
    RubricMetrics,
    QuestionEfficacy,
    generate_calibration_report,
    save_calibration_report,
    get_calibration_report,
)
from org.interview_link import (
    generate_token,
    resolve_token,
    mark_token_used,
    get_token_status,
    list_tokens,
    revoke_token,
    TokenError,
)
from org.recording import (
    save_candidate_recording,
    get_candidate_interview_status,
)
from org.applications_models import (
    Application,
    ApplicationStatus,
)
from org.applications_store import (
    list_applications,
    get_application,
    get_application_by_email_and_job,
    create_application,
    update_application,
    delete_application,
)
from org.cv_scorer import (
    score_application,
    screen_applications_for_job,
)

__all__ = [
    "Candidate",
    "CandidateStage",
    "EvaluationCriteria",
    "EvaluationDefaults",
    "InterviewSession",
    "InterviewStatus",
    "Job",
    "JobStatus",
    "JobStats",
    "JobType",
    "Member",
    "OrgSettings",
    "Role",
    "OrgStore",
    "create_job",
    "get_job",
    "list_jobs",
    "update_job",
    "delete_job",
    "create_candidate",
    "get_candidate",
    "list_candidates",
    "update_candidate_stage",
    "update_candidate_score",
    "delete_candidate",
    "get_settings",
    "update_settings",
    "add_member",
    "remove_member",
    "set_roles",
    "set_evaluation_defaults",
    "create_interview_session",
    "get_interview_session",
    "list_interview_sessions",
    "update_interview_session",
    "delete_interview_session",
    "save_candidate_cv",
    "get_candidate_cv_path",
    "XRayEvidenceItem",
    "XRayReport",
    "generate_xray_report",
    "save_xray_report",
    "Challenge",
    "ChallengeResult",
    "generate_challenges",
    "get_challenges",
    "submit_challenge_response",
    "get_decision_confidence",
    "CalibrationReport",
    "IntentAlignment",
    "RubricMetrics",
    "QuestionEfficacy",
    "generate_calibration_report",
    "save_calibration_report",
    "get_calibration_report",
    "generate_token",
    "resolve_token",
    "mark_token_used",
    "get_token_status",
    "list_tokens",
    "revoke_token",
    "TokenError",
    "save_candidate_recording",
    "get_candidate_interview_status",
    "Application",
    "ApplicationStatus",
    "list_applications",
    "get_application",
    "get_application_by_email_and_job",
    "create_application",
    "update_application",
    "delete_application",
    "score_application",
    "screen_applications_for_job",
]
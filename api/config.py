import json

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    database_url: str

    # Auth
    jwt_secret: str
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7
    jwt_refresh_grace_period_seconds: int = 30

    # Claude API
    claude_api_key: str

    # Shared secret for POST /internal/grading/drain. Empty disables
    # the endpoint (503) rather than leaving it open — an unguarded
    # drain lets anyone force every pending class to grade on demand.
    grading_drain_token: str = ""

    # Student homework photos (api/core/photo_store.py) — an S3-compatible
    # bucket (Railway Storage Bucket in production; private, presigned
    # reads). Unset PHOTO_BUCKET in development/test stores pages on local
    # disk under `photo_local_dir` instead, served by a signed dev route at
    # `photo_local_base_url`. Production refuses uploads without a bucket.
    photo_bucket: str = ""
    photo_bucket_endpoint: str = ""
    photo_bucket_region: str = "auto"
    photo_bucket_access_key_id: str = ""
    photo_bucket_secret_access_key: str = ""
    photo_local_dir: str = ""
    photo_local_base_url: str = "http://localhost:8000"

    # Sentry
    sentry_dsn: str = ""

    # App
    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: list[str] = [
        "http://localhost:8081",
        "http://localhost:3000",
        "https://veradicai.com",
        "https://www.veradicai.com",
        "https://math-teacher-app-eight.vercel.app",
    ]

    # LLM Models
    # Sonnet 4.6 is priced identically to Sonnet 4.0 per Anthropic's
    # pricing table ($3 input / $15 output per MTok), so the bump is
    # cost-neutral. Env var override still available via LLM_MODEL_SONNET.
    llm_model_sonnet: str = "claude-sonnet-4-6"
    llm_model_haiku: str = "claude-haiku-4-5-20251001"
    # Reads students' handwriting. On 50 of the hardest real problems,
    # checked blind against the photos, it made 2 reading errors to
    # Sonnet 4.6's 30.
    # Also grades. Told that the answer key's theorem isn't required,
    # Sonnet 4.6 gave an SSA proof labelled SAS full credit in 4 of 6 runs;
    # Opus gave it partial credit every time, and full credit to valid
    # alternatives (Triangle Sum, AAS), 6 of 6 runs on each case.
    llm_model_opus: str = "claude-opus-5-5"

    # Cost Alerting
    daily_cost_limit_usd: float = 50.0

    # Request size limit (bytes) - 10MB
    max_request_size: int = 10 * 1024 * 1024

    # Frontend URL (used for password reset links, etc.)
    frontend_url: str = "https://veradicai.com"

    # Email (Resend)
    resend_api_key: str = ""
    email_from_address: str = "Veradic AI <support@veradicai.com>"
    admin_alert_emails: list[str] = [
        "ben@veradicai.com",
        "nathaniel@veradicai.com",
        "support@veradicai.com",
    ]

    # Self-serve teacher trial (api/core/teacher_trial.py). A teacher who
    # signs up on the website, with no school contract, gets a free
    # account on a personal (kind='individual') school for this many days,
    # capped so one free account can't run up an open-ended AI bill:
    # a graded homework costs about $0.37, so the turn-in cap bounds a
    # trial's grading spend at roughly cap x $0.37.
    teacher_trial_days: int = 42
    teacher_trial_max_sections: int = 4
    teacher_trial_max_students: int = 200
    teacher_trial_max_submissions: int = 500
    # The paid self-serve Teacher plan (Stripe, the Teacher Pro checkout in
    # api/routes/billing.py) a teacher can move to when the trial ends.
    # The price shown in the app; what Stripe charges is the Price behind
    # TEACHER_PRO_STRIPE_PRICE_ID, which must be set to match. Its limits
    # apply to self-serve teachers only; turn-ins reset each calendar month
    # (UTC).
    teacher_plan_price_usd_month: int = 29
    teacher_plan_max_sections: int = 1
    teacher_plan_max_students: int = 50
    teacher_plan_max_submissions_per_month: int = 300
    # How long the "confirm your email" link in a signup email works.
    teacher_signup_link_hours: int = 48

    # Subscriptions
    revenuecat_webhook_secret: str = ""
    bypass_subscription: bool = False

    # Stripe (teacher self-serve subscription)
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    teacher_pro_stripe_price_id: str = ""
    stripe_checkout_success_url: str = "https://veradicai.com/pricing/success"
    stripe_checkout_cancel_url: str = "https://veradicai.com/pricing"
    stripe_portal_return_url: str = "https://veradicai.com/pricing"

    @field_validator("cors_origins", "admin_alert_emails", mode="before")
    @classmethod
    def parse_string_list(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            return [str(item) for item in json.loads(v)]
        return v

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()

"""Institution-scoped, non-authoritative P3 provider adapter."""

from google import genai
from google.genai import types

from pydantic import ValidationError

from backend.app.models.schemas import LLMExplanation


class P3ProviderError(Exception):
    """Safe provider execution error with a stable failure code."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def generate_p3_explanation(
    *,
    provider,
    deployment,
    credential,
    timeout_seconds,
    capability,
    facts,
):
    """Generate a bounded explanation; never make operational decisions."""

    if provider != "gemini":
        raise P3ProviderError("provider_not_supported")

    if not isinstance(credential, str) or not credential.strip():
        raise P3ProviderError("credential_unavailable")

    if not isinstance(facts, dict):
        raise P3ProviderError("invalid_context")

    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or not 1 <= timeout_seconds <= 30
    ):
        raise P3ProviderError("invalid_timeout")

    outcome_rule = (
        " For outcome_review, describe only observed counts and coverage exclusions "
        "in the supplied window; never claim causal impact or attribute change solely "
        "to an intervention."
        if capability == "outcome_review"
        else ""
    )

    prompt = (
        "You are an explanation-only component in an academic operations "
        "system. Explain only the supplied deterministic facts. "
        "Do not infer missing learner circumstances, recommend interventions, "
        "change decisions, create cases, or initiate actions. "
        "Return JSON with summary, reasons (maximum 5), confidence_note, and "
        "citations (each referencing exact source_type, source_id, and revision "
        "from the supplied facts only — never fabricate or extrapolate IDs). "
        f"Explicitly acknowledge evidence limitations.{outcome_rule}\n\n"
        f"Capability: {capability}\n"
        f"Deterministic facts: {facts}"
    )

    try:
        client = genai.Client(
            api_key=credential,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,
            ),
        )

        response = client.models.generate_content(
            model=deployment,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=LLMExplanation,
                temperature=0,
            ),
        )

        parsed = LLMExplanation.model_validate_json(response.text)

        if len(parsed.reasons) > 5:
            raise P3ProviderError("provider_output_invalid")

        return parsed.model_dump()

    except P3ProviderError:
        raise
    except ValidationError:
        raise P3ProviderError("provider_output_invalid") from None
    except Exception as exc:
        error_name = type(exc).__name__.lower()

        if "timeout" in error_name:
            code = "provider_timeout"
        elif "quota" in error_name or "resourceexhausted" in error_name:
            code = "provider_quota_exhausted"
        else:
            code = "provider_execution_failed"

        raise P3ProviderError(code) from None

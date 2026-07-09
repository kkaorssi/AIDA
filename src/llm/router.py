"""Model router — selects the appropriate LLM client for a given task type.

task_type values:
  "plan"     — Step 1 (AnalyseStep): short analysis, structured JSON output.
               Uses PLAN_LLM_BACKEND when configured (e.g. a cloud API model).
  "generate" — Step 2 (EditStep / draft): token generation with streaming.
               Always uses the default LLM_BACKEND (typically on-premises vLLM).

When PLAN_LLM_BACKEND is not set, both task types resolve to the same
default client — no routing overhead, fully backwards compatible.
"""

from __future__ import annotations

from src.llm.base import LLMClient


class ModelRouter:
    """Returns the appropriate LLM client for a given task type.

    Args:
        default_client: Client used for "generate" tasks and as the fallback
                        for "plan" tasks when no dedicated plan client is set.
        plan_client:    Client used for "plan" tasks.  When None, falls back
                        to default_client.
    """

    def __init__(
        self,
        default_client: LLMClient,
        plan_client: LLMClient | None = None,
    ) -> None:
        self._default = default_client
        self._plan = plan_client if plan_client is not None else default_client

    def for_task(self, task_type: str) -> LLMClient:
        """Return the LLM client configured for task_type.

        Args:
            task_type: "plan" or "generate".  Any unknown value returns the
                       default (generate) client.

        Returns:
            The appropriate LLMClient instance.
        """
        if task_type == "plan":
            return self._plan
        return self._default

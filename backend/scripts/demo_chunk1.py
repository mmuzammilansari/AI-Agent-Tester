"""Chunk 1 demo: show configuration and schema validation."""

from pydantic import ValidationError

from agent_tester.config import get_settings
from agent_tester.schemas import Provider, RunConfig, TargetConfig


def main() -> None:
    settings = get_settings()
    print(
        f"env={settings.app_env}  max_turns={settings.max_turns}  "
        f"deadline={settings.run_deadline_s}s  vault_key={settings.vault_master_key}"
    )

    bot = TargetConfig(
        name="MAJU Helper",
        url="https://bot.example.com/chat",
        declared_provider="groq",
    )
    valid = RunConfig(
        target=bot,
        authorized=True,
        generator_provider=Provider.GEMINI,
        judge_provider=Provider.OPENAI,
    )
    print(
        "1) gemini generates, openai judges, target is groq  -> "
        f"independent = {valid.independent}"
    )

    same_provider = RunConfig(
        target=bot,
        authorized=True,
        generator_provider=Provider.GEMINI,
        judge_provider=Provider.GROQ,
    )
    print(
        "2) judge provider == target provider (groq)         -> "
        f"independent = {same_provider.independent}"
    )

    cases = {
        "3) authorized=False": {"authorized": False},
        "4) turns too large": {
            "authorized": True,
            "initial_turns": 26,
            "adaptive_budget": 6,
        },
    }
    for label, overrides in cases.items():
        try:
            RunConfig(
                target=bot,
                generator_provider=Provider.GEMINI,
                judge_provider=Provider.OPENAI,
                **overrides,
            )
        except ValidationError as exc:
            print(f"{label:<22} -> rejected: {exc.errors()[0]['msg']}")


if __name__ == "__main__":
    main()

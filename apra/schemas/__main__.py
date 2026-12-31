"""Write the JSON Schema of every contract to docs/schemas/ (for reviewing and for Ollama `format=`)."""
import json

from apra import config
from apra.schemas import CONTRACTS


def main() -> None:
    out = config.ROOT_DIR / "docs" / "schemas"
    out.mkdir(parents=True, exist_ok=True)
    for model in CONTRACTS:
        path = out / f"{model.__name__}.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2), encoding="utf-8")
        print("wrote", path.relative_to(config.ROOT_DIR))


if __name__ == "__main__":
    main()

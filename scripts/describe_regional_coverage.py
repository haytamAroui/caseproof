"""Read the static regional coverage manifest. No HTTP, credentials, database or source payload."""
import json

from application.litigation.issuing_authorities import coverage_panel

if __name__ == "__main__":
    print(json.dumps(coverage_panel(), ensure_ascii=False, indent=2))

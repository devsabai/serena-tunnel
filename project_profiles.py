"""Saved project choices stored next to the portable app's settings."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re


LANGUAGE_SERVER_ID = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")


def parse_language_servers(text):
    servers = tuple(dict.fromkeys(part.strip().lower() for part in text.split(",") if part.strip()))
    if any(not LANGUAGE_SERVER_ID.fullmatch(server) for server in servers):
        raise ValueError("Enter comma-separated language server IDs, such as python, typescript.")
    return servers


@dataclass(frozen=True)
class ProjectProfile:
    name: str
    path: str
    language_servers: tuple[str, ...] = ()

    @classmethod
    def from_inputs(cls, name, path, servers):
        name, path = name.strip(), path.strip()
        if not name:
            raise ValueError("Enter a project name.")
        if not path or not Path(path).is_dir():
            raise ValueError("Choose an existing project folder.")
        return cls(name, str(Path(path).resolve()), parse_language_servers(servers))


def load_profiles(home):
    try:
        entries = json.loads((home / "projects.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(entries, list):
        raise ValueError("projects.json must contain a list of projects.")
    profiles = {}
    for entry in entries:
        name, path = entry["name"], entry["path"]
        servers = entry.get("language_servers", [])
        if not isinstance(name, str) or not isinstance(path, str) or not isinstance(servers, list):
            raise ValueError("Invalid saved project name, path, or language servers.")
        profile = ProjectProfile(name, path, parse_language_servers(",".join(servers)))
        profiles[profile.name] = profile
    return profiles


def save_profiles(home, profiles):
    temporary = home / "projects.json.tmp"
    temporary.write_text(json.dumps([asdict(profile) for profile in profiles.values()], ensure_ascii=False, indent=2),
                         encoding="utf-8")
    temporary.replace(home / "projects.json")

"""Extract the validated release notes for a package version."""


def release_notes(changelog: str, version: str) -> str:
    """Return the exact version section or raise ValueError if it lacks notes."""
    lines = changelog.splitlines()
    heading = f"## {version}"

    try:
        start = lines.index(heading)
    except ValueError as err:
        raise ValueError(f"CHANGELOG.md is missing a {heading} section") from err

    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            end = index
            break

    body = "\n".join(lines[start + 1 : end]).rstrip()
    if not body:
        raise ValueError(f"CHANGELOG.md section {heading} is empty")
    return f"{heading}\n{body}\n"

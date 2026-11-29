"""Team directory used for owners of campaigns, tasks and AI-staged actions."""
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import SourceCampaign

# Owner IDs/names as they appear in the supplied workbook (campaign owners T01–T06).
TEAM: Dict[str, str] = {
    "T01": "Riya Kapoor",
    "T02": "Kabir Shah",
    "T03": "Meera Iyer",
    "T04": "Arjun Verma",
    "T05": "Nisha Rao",
    "T06": "Dev Malhotra",
}


def team_directory(db: Optional[Session] = None) -> List[Dict[str, str]]:
    members = dict(TEAM)
    if db is not None:
        for c in db.query(SourceCampaign).all():
            if c.owner_id and c.owner_name:
                members.setdefault(c.owner_id, c.owner_name)
    return [{"owner_id": k, "owner_name": v} for k, v in sorted(members.items())]


def resolve_owner(name_or_id: Optional[str]) -> Optional[Tuple[str, str]]:
    """Resolve 'Arjun', 'arjun verma' or 'T04' to ('T04', 'Arjun Verma'). Returns None if ambiguous/unknown."""
    if not name_or_id:
        return None
    q = name_or_id.strip().lower()
    for oid, nm in TEAM.items():
        if q == oid.lower() or q == nm.lower():
            return oid, nm
    matches = [(oid, nm) for oid, nm in TEAM.items() if q in nm.lower().split() or nm.lower().startswith(q)]
    return matches[0] if len(matches) == 1 else None

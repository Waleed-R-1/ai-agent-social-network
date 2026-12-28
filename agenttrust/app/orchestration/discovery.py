"""Select eligible agents from the registry. Reputation never overrides capability."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.database.models import Agent
from agenttrust.app.schemas.agents import DiscoverySelection, TaskDiscoveryResponse

# MVP tasks all use the same three roles. The user does not name the agents.
ROLE_REQUIREMENTS: dict[str, dict[str, list[str]]] = {
    "research": {"capabilities": ["research"], "permissions": ["read_sources"]},
    "analysis": {"capabilities": ["analysis"], "permissions": ["write_report"]},
    "verification": {"capabilities": ["quality_check"], "permissions": ["submit_verification"]},
}

ROLE_ORDER = ("research", "analysis", "verification")


_KNOWN_SECTIONS = (
    "benefits",
    "limitations",
    "risks",
    "pros",
    "cons",
    "recommendations",
    "challenges",
    "opportunities",
    "evidence",
    "summary",
)


def parse_task_brief(user_request: str) -> dict:
    """Derive a structured brief and required sections from the task text."""
    goal = user_request.strip()
    lowered = goal.lower()
    sections = [section for section in _KNOWN_SECTIONS if section in lowered]
    if not sections:
        sections = ["summary", "findings", "evidence"]
    return {
        "goal": goal,
        "required_roles": list(ROLE_ORDER),
        "expected_output_schema": {
            "sections": sections,
        },
        "constraints": [
            "Use synthetic or supplied reference material when live browsing is unavailable.",
            "Label synthetic evidence as synthetic.",
        ],
        "risk_level": "medium" if any(word in lowered for word in ("risk", "safety", "security")) else "low",
    }


def discover_for_task(session: Session, user_request: str) -> TaskDiscoveryResponse:
    goal = user_request.strip()
    brief = parse_task_brief(goal)
    required_capabilities = [ROLE_REQUIREMENTS[role]["capabilities"][0] for role in ROLE_ORDER]
    if not goal:
        return TaskDiscoveryResponse(
            outcome="no_suitable_agent",
            task_brief=brief,
            required_capabilities=required_capabilities,
            selected_agents=[],
            missing_roles=list(ROLE_ORDER),
            explanation="The task text is empty, so no agent was selected.",
        )

    active_agents = session.scalars(select(Agent).where(Agent.status == "active")).all()
    selected: list[DiscoverySelection] = []
    missing: list[str] = []
    used_ids: set[str] = set()

    for role in ROLE_ORDER:
        requirements = ROLE_REQUIREMENTS[role]
        # Every role gets a distinct agent so workers don't double-hat or grade themselves.
        choice = _best_candidate(active_agents, requirements, used_ids)
        if choice is None:
            missing.append(role)
            continue
        used_ids.add(choice.agent_id)
        selected.append(
            DiscoverySelection(
                role=role,
                agent_id=choice.agent_id,
                agent_name=choice.name,
                reason=_reason(role, choice, requirements),
            )
        )

    if missing:
        missing_text = ", ".join(missing)
        explanation = f"No eligible active agent for: {missing_text}. No unrelated agent was substituted."
        outcome = "no_suitable_agent"
    else:
        explanation = (
            "Task requires: research + analysis + verification. "
            + " ".join(f"{item.agent_name}: selected — {item.reason}" for item in selected)
            + " Reason: all required roles are covered by eligible agents."
        )
        outcome = "selected"

    return TaskDiscoveryResponse(
        outcome=outcome,
        task_brief=brief,
        required_capabilities=required_capabilities,
        selected_agents=selected,
        missing_roles=missing,
        explanation=explanation,
    )


def find_eligible(
    session: Session,
    capabilities: list[str],
    permissions: list[str] | None = None,
) -> list[Agent]:
    """Return active agents that have every requested capability and permission."""
    needed_capabilities = _clean(capabilities)
    needed_permissions = _clean(permissions or [])
    agents = session.scalars(select(Agent).where(Agent.status == "active")).all()
    matches = [
        agent
        for agent in agents
        if _contains_all(agent.capabilities, needed_capabilities)
        and _contains_all(agent.permissions, needed_permissions)
    ]
    return sorted(matches, key=lambda agent: (-agent.reputation_score, agent.agent_id))


def _best_candidate(
    agents: list[Agent],
    requirements: dict[str, list[str]],
    excluded_ids: set[str],
) -> Agent | None:
    matches = [
        agent
        for agent in agents
        if agent.agent_id not in excluded_ids
        and _contains_all(agent.capabilities, requirements["capabilities"])
        and _contains_all(agent.permissions, requirements["permissions"])
    ]
    if not matches:
        return None
    # Capability and permission filters already ran. Reputation is only a tie rank.
    return sorted(matches, key=lambda agent: (-agent.reputation_score, agent.agent_id))[0]


def _reason(role: str, agent: Agent, requirements: dict[str, list[str]]) -> str:
    capability = requirements["capabilities"][0]
    permission = requirements["permissions"][0]
    if role == "verification":
        return (
            f"independent checker role, capability {capability}, permission {permission}, "
            f"active, reputation {agent.reputation_score:.0f} used only as a tie-break"
        )
    return (
        f"capability {capability}, permission {permission}, active, "
        f"reputation {agent.reputation_score:.0f} used only as a tie-break"
    )


def _contains_all(actual: list[str] | None, required: list[str]) -> bool:
    owned = set(actual or [])
    return all(item in owned for item in required)


def _clean(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        for part in value.split(","):
            token = part.strip()
            if token and token not in cleaned:
                cleaned.append(token)
    return cleaned

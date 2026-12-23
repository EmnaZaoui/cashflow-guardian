"""Recommendation Agent : deux graphes LangGraph.

Planification : diagnose -> propose -> simulate -> [compose] -> finalize
  Les décisions (quoi proposer, quoi retenir) sont des règles + l'outil de simulation.
Narration : [narrate -> verify] -> finalize
  Le LLM local (Ollama) ne fait que rédiger la justification. Tout chiffre absent des faits fait rejeter
  son texte, remplacé par le texte généré par règles.
"""
import json
import logging
from dataclasses import dataclass
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from app.extraction import llm_client
from app.extraction.errors import LlmError
from app.extraction.settings import ExtractionSettings
from app.recommendation import engine
from app.risk.agent import allowed_numbers, unsupported_numbers

log = logging.getLogger(__name__)

SYSTEM_FR = (
    "Tu es un conseiller de trésorerie pour une PME tunisienne. Tu reçois des recommandations déjà "
    "calculées et testées par un simulateur (JSON). Rédige en français, de façon factuelle et concise. "
    "RÈGLES : n'invente aucun chiffre, aucune date, aucun nom ; recopie les montants exactement comme "
    "fournis ; ne change ni l'ordre ni le résultat des simulations ; présente chaque action comme une "
    "proposition à valider par le responsable financier, sans garantie de résultat. "
    'Réponds UNIQUEMENT avec un objet JSON : {"summary": "...", "explanations": '
    '[{"ref": "R1", "text": "..."}]}. Une justification de 2 à 3 phrases par recommandation, en '
    "reprenant exactement la référence (ref) fournie."
)


@dataclass(frozen=True)
class AgentTools:
    """Outil de simulation : actions -> SimResult (fourni par le service, avec les données de l'entreprise)."""

    simulate: Callable


def _t(state, label: str) -> list:
    return list(state.get("trace", [])) + [label]


# =========================================================================== planification
class PlanState(TypedDict, total=False):
    inp: object
    tools: AgentTools
    reference: object
    diag: dict
    candidates: list
    plan: dict | None
    warnings: list
    result: dict
    trace: list


def diagnose(state: PlanState):
    reference = state["tools"].simulate([])
    diag = engine.diagnose(state["inp"], reference.summary)
    return {"reference": reference, "diag": diag, "trace": _t(state, "diagnose")}


def propose(state: PlanState):
    return {"candidates": engine.propose(state["inp"], state["diag"]), "trace": _t(state, "propose")}


def simulate_candidates(state: PlanState):
    kept, warnings = engine.evaluate_candidates(
        state["candidates"], state["diag"], state["tools"].simulate, state["reference"])
    return {"candidates": kept, "warnings": list(state.get("warnings", [])) + warnings,
            "trace": _t(state, "simulate")}


def route_after_simulation(state: PlanState) -> str:
    worth_composing = state["diag"]["needs_action"] and any(c.evaluation for c in state["candidates"])
    return "compose" if worth_composing else "finalize"


def compose(state: PlanState):
    plan = engine.compose_plan(state["diag"], state["candidates"], state["tools"].simulate, state["reference"])
    return {"plan": plan, "trace": _t(state, "compose")}


def finalize_plan(state: PlanState):
    result = engine.assemble(state["inp"], state["diag"], state["candidates"], state.get("plan"),
                             state.get("warnings", []))
    result["trace"] = _t(state, "finalize")
    return {"result": result}


def build_plan_graph():
    graph = StateGraph(PlanState)
    graph.add_node("diagnose", diagnose)
    graph.add_node("propose", propose)
    graph.add_node("simulate", simulate_candidates)
    graph.add_node("compose", compose)
    graph.add_node("finalize", finalize_plan)

    graph.add_edge(START, "diagnose")
    graph.add_edge("diagnose", "propose")
    graph.add_edge("propose", "simulate")
    graph.add_conditional_edges("simulate", route_after_simulation,
                                {"compose": "compose", "finalize": "finalize"})
    graph.add_edge("compose", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


_plan_graph = None


def run_plan(inp, tools: AgentTools) -> dict:
    """Point d'entrée : renvoie outcome, diagnostic, plan combiné et recommandations simulées."""
    global _plan_graph
    if _plan_graph is None:
        _plan_graph = build_plan_graph()
    state = _plan_graph.invoke({"inp": inp, "tools": tools, "warnings": [], "trace": []})
    return state["result"]


# =========================================================================== narration (LLM local)
class NarrationState(TypedDict, total=False):
    facts: dict
    settings: ExtractionSettings
    raw: dict
    texts: dict
    summary_text: str | None
    llm_used: bool
    warnings: list
    result: dict
    trace: list


def route_start(state: NarrationState) -> str:
    use_llm = state["settings"].ollama_enabled and bool(state["facts"].get("recommendations"))
    return "narrate" if use_llm else "finalize"


def narrate(state: NarrationState):
    warnings = list(state.get("warnings", []))
    user = ("Faits de l'analyse (JSON). Rédige le résumé et une justification par recommandation.\n"
            + json.dumps(state["facts"], ensure_ascii=False))
    try:
        raw = llm_client.chat_json(state["settings"], SYSTEM_FR, user)
    except LlmError as exc:
        warnings.append(f"LLM local indisponible ({exc}) : justifications générées par règles.")
        return {"warnings": warnings, "llm_used": False, "raw": {}, "trace": _t(state, "narrate:unavailable")}
    return {"warnings": warnings, "llm_used": True, "raw": raw, "trace": _t(state, "narrate")}


def verify(state: NarrationState):
    warnings = list(state.get("warnings", []))
    allowed = allowed_numbers(state["facts"])
    refs = {r["ref"] for r in state["facts"].get("recommendations", [])}
    raw = state.get("raw") or {}

    texts: dict[str, str] = {}
    for item in raw.get("explanations") or []:
        if not isinstance(item, dict):
            continue
        ref, text = item.get("ref"), item.get("text")
        if ref not in refs or not isinstance(text, str) or not text.strip():
            continue
        bad = unsupported_numbers(text, allowed)
        if bad:
            warnings.append(f"Justification du LLM rejetée pour {ref} (chiffres absents des faits : "
                            f"{', '.join(bad[:3])}).")
            continue
        texts[ref] = text.strip()[:1200]

    summary, kept = raw.get("summary"), None
    if isinstance(summary, str) and summary.strip():
        if unsupported_numbers(summary, allowed):
            warnings.append("Résumé du LLM rejeté (chiffres absents des faits).")
        else:
            kept = summary.strip()[:600]
    return {"texts": texts, "summary_text": kept, "warnings": warnings, "trace": _t(state, "verify")}


def finalize_narration(state: NarrationState):
    return {"result": {
        "summary": state.get("summary_text"),
        "explanations": [{"ref": ref, "text": text} for ref, text in (state.get("texts") or {}).items()],
        "llm_used": bool(state.get("llm_used")),
        "warnings": state.get("warnings", []),
        "trace": _t(state, "finalize"),
    }}


def build_narration_graph():
    graph = StateGraph(NarrationState)
    graph.add_node("narrate", narrate)
    graph.add_node("verify", verify)
    graph.add_node("finalize", finalize_narration)

    graph.add_conditional_edges(START, route_start, {"narrate": "narrate", "finalize": "finalize"})
    graph.add_edge("narrate", "verify")
    graph.add_edge("verify", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


_narration_graph = None


def run_narration(facts: dict, settings: ExtractionSettings) -> dict:
    global _narration_graph
    if _narration_graph is None:
        _narration_graph = build_narration_graph()
    state = _narration_graph.invoke({
        "facts": facts, "settings": settings, "warnings": [], "texts": {}, "llm_used": False, "trace": [],
    })
    return state["result"]
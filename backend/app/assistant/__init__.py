"""Phase 7: the assistant orchestrator that coordinates the emergency engine, NLP, the experimental ML model and RAG.

    from backend.app.assistant import process_message
    reply = process_message("What are the common symptoms of dengue?", session_id="abc")
"""
from .assistant_orchestrator import AssistantOrchestrator, get_orchestrator, process_message

__all__ = ["AssistantOrchestrator", "get_orchestrator", "process_message"]

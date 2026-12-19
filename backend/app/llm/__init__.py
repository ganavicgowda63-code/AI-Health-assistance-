"""Everything that talks to a language model: the Claude and Ollama wrappers, the instructions they are given and the checks on what they write."""
from .claude import GroundedLLM, LLMAnswer, get_llm
from .ollama import OllamaGroundedLLM

__all__ = ["GroundedLLM", "OllamaGroundedLLM", "LLMAnswer", "get_llm"]

"""Phase 5: natural language processing for HealthAssist (educational prototype).

    from backend.app.nlp.nlp_pipeline import process_user_message
    process_user_message("I have severe headaches since yesterday")   # -> structured dict: intent, symptoms (with negation), entities, what could not be understood

Nothing is imported here on purpose: importing the package stays cheap and loads no data. The vocabulary (Phase 2 files) and the lemmatiser load on first use.
It never diagnoses or advises, and it is independent of the Phase 3 emergency engine, which always reads the original message first and keeps priority (see nlp_pipeline.py).
"""

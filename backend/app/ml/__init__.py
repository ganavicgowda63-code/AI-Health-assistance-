"""Phase 4: an EXPERIMENTAL symptom-category text classifier (educational prototype).

It matches a short symptom description to one of 105 symptom categories from a single synthetic dataset, to study text classification. It does NOT diagnose, give advice or
assess risk, and it is NOT connected to the chat, the API or the emergency engine. The emergency engine (backend/app/emergency) always comes first and is never overridden.

    from backend.app.ml.predict import predict_symptom_category

Nothing is imported here on purpose: importing the package must stay cheap and must not load a model. Train with `python -m backend.app.ml.train_model`.
"""

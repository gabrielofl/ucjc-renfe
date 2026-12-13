"""The assistant. Read in this order:

    pipeline.py    the 5 steps of every answer, top to bottom (start here)
    planner.py     which tools answer a question (keyword rules, no model)
    tools.py       the read-only tools: network data, risk analysis, manual search (RAG service)
    prompts.py     what the model reads: system prompt, evidence, answer format; rule-based fallback
    llm.py         the only place that calls the chat model (Ollama)
    guardrails.py  checks before and after the model
    citations.py   how a fragment is cited, e.g. [CR-RET-01]
    main.py        HTTP: POST /chat, POST /explain/{alert_id}, GET /tools
"""

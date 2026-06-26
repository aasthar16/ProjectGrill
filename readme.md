projectgrill/
├── app.py                          # Thin entrypoint: sidebar UI, active thread routing
├── requirements.txt
├── .streamlit/
│   └── secrets.toml.example        # Database URL and API keys go here
│
├── graph/
│   ├── __init__.py
│   ├── state.py                    # GraphState schema
│   ├── builder.py                  # StateGraph wiring + compile(checkpointer=PostgresSaver())
│   ├── checkpointer.py             # Database connection pool and checkpointer setup
│   ├── chat_sessions.py            # NEW: Manages the custom index for the sidebar history
│   └── nodes/
│       ├── __init__.py
│       ├── ingestion.py            
│       ├── crag.py                 
│       ├── analysis.py             
│       ├── pitch.py                
│       ├── interview.py            
│       └── evaluation.py           
│
├── mcp_clients/
│   ├── __init__.py
│   ├── github_client.py            # Uses REST API for MVP instead of heavy MCP server
│   └── filesystem_client.py
│
├── prompts/
│   ├── interviewer_persona.md
│   ├── crag_grader.md
│   ├── codebase_analysis.md        # NEW: Added for the analysis node
│   ├── self_critique_question.md
│   ├── self_critique_evaluation.md
│   ├── evaluation_rubric.md
│   └── resume_bullet.md
│
├── ui/
│   ├── __init__.py
│   ├── session.py                  # NEW: Handles user ID, login, and active thread selection
│   ├── graph_runner.py             # Safely handles Command(resume=...)
│   ├── interrupt_router.py         # Routes interrupt["kind"] to the right widget
│   ├── components.py               # Visual UI cards
│   └── styles.py
│
├── config/
│   ├── settings.py                 
│   └── langsmith_setup.py
│
└── tests/
    ├── test_graph_state.py
    ├── test_crag_loop.py
    └── test_nodes/
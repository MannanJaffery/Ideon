# AI-Usage Log

| Date | Tool | What you asked for | What you changed | Why |
| :--- | :--- | :--- | :--- | :--- |
| 2026-12-04 | Antigravity AI | End-to-end architecture plan and module layout | Grouped M8/M9/M12 into `services/agents/` and M6/M6i/M7 into `services/kb/`; added all 5 sources and Groq fallback | Keep local K8s resource usage low and match free API constraints |
| 2026-12-05 | Antigravity AI | Centralized Pydantic schemas & M11 Verdict Engine | Verified Section 5.4 worked example math and added duplicate-gate differentiation >= 3 check | Ensure exact deterministic compliance with Project.pdf |
| 2026-12-05 | Antigravity AI | M5 Tool Layer, M4 Scouts, M6 Hybrid RAG, and React UI | Added YC/Product Hunt/Reddit alongside HN/GitHub; configured runtime `env.js` in Nginx UI container | Avoid hardcoded localhost and cover all 5 sources |
| 2026-12-05 | Antigravity AI | Dockerfiles, GitHub Actions, Jenkinsfile, and K8s NetworkPolicy | Tuned CPU/memory requests & limits to low-footprint values for local cluster stability | Smooth local K8s execution with `NetworkPolicy` enforcement |

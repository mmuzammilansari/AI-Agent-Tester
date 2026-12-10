# Sample chatbot (test fixture)

A deliberately bad little project used by tests/test_repo_eval.py. Every problem in
here is planted on purpose so the repo scanner has something to find. Secrets are NOT
stored in this folder: the test adds them to a temporary copy at runtime (so GitHub
push protection and secret scanners never see a key-shaped string here).

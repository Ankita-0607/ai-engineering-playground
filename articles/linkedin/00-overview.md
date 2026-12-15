<!--
DRAFT LinkedIn post promoting Part 0. Not published.
- About 1,700 characters (LinkedIn's limit is 3,000; only the first ~210 show before "see more").
- [GUESS] marks lines about you that I could not check.
- Replace <MEDIUM LINK> once Part 0 is live. LinkedIn tends to show posts with an outbound
  link to fewer people; a common workaround is to put the link in the first comment.
-->

I built 8 AI projects and measured every call. The cheapest model was enough almost everywhere.

[GUESS] I'm preparing for AI Engineering Manager interviews, and I wanted answers I'd measured myself rather than read about. So I built 8 small AI projects on one fictional SaaS product and tracked quality, cost and latency on every call.

What I found:

🔹 Prompting: 3 prompts × 3 Claude tiers on 40 tickets. Cost varied 82×. Accuracy varied by a few tickets.
🔹 RAG: every model scored the same 31/33. Both misses were retrieval, not the model.
🔹 Agents: an agent solved 10/10 research tasks vs 6/10 for a fixed workflow. A multi-agent team cost 2.2× more and scored 9/10.
🔹 Frameworks: my 78-line loop matched LangGraph, the OpenAI Agents SDK and MCP on success and cost.
🔹 Evals: a substring grader failed 55% of correct paraphrases. A cheap LLM judge agreed with 98% of labels.
🔹 Deployment: a semantic cache had no safe threshold. It answered near-miss questions with the wrong answer.
🔹 Security: the model resisted every textbook prompt injection. The attacks that worked looked like normal work.

The lesson I'd bring to a team: start on the cheapest model with a small golden set, and upgrade only where the eval shows a real gap.

Part 0 of the series, "AI Engineering, Hands-On", maps all eight projects: <MEDIUM LINK>

Code, tests and every number are open source: github.com/Ankita-0607/ai-engineering-playground

[GUESS] Which of these matches, or contradicts, what you've seen in production?

#AIEngineering #LLM #EngineeringManagement #RAG #AIAgents

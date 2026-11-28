# Connector review

Review independently of the author. Confirm that the change satisfies the linked intent, design, and acceptance criteria. Check client isolation, access control, tool scope, secret handling, and error paths when they are affected. Examine the verification evidence and flag meaningful gaps before approval. Review changes to prompts, skills, tools, and evaluation cases together.

For changes submitted as a PR, a repository collaborator approves the final PR head. The Oracle operator authorizes connector releases directly from the tip of `master` after regression and MCP evaluation checks pass for that commit.

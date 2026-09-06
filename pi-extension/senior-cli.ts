/**
 * Senior CLI Extension for Pi
 *
 * Registers tools that let the LLM consult an external "senior" advisor
 * (DeepSeek Reasoner / OpenAI gpt-4o) via the senior-cli Python tool.
 *
 * Tools registered:
 *   - senior_ask     General consultation
 *   - senior_quant   Quantitative trading consultation (BYMA/Merval)
 *   - senior_review  Code review of a specific file
 *   - senior_context Audit the context that would be sent to the model
 *
 * Requirements:
 *   - senior-cli installed: pip install -e . (from senior-cli repo)
 *   - DEEPSEEK_API_KEY and OPENAI_API_KEY in environment
 *
 * Placement: ~/.pi/agent/extensions/senior-cli.ts
 */

import { execFileSync } from "node:child_process";
import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

const TIMEOUT_MS = 120_000; // 2 minutes — deepseek-reasoner can be slow
const HTTP_TIMEOUT_MS = Number(process.env.SENIOR_TIMEOUT_S || "900") * 1000; // HTTP usa polling mas generoso
const SENIOR_URL = (process.env.SENIOR_URL || "").replace(/\/+$/, "");
const HTTP_POLL_MS = Number(process.env.SENIOR_POLL_INTERVAL || "3000");

interface HttpExtra {
	provider?: string;
	project?: string;
	session?: string;
	user?: string;
	project_dir?: string;
	graham_context?: string;
}

async function httpConsult(
	subcommand: string,
	question: string,
	extra: HttpExtra,
): Promise<SeniorResult> {
	try {
		const created = await fetch(`${SENIOR_URL}/consulta`, {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({
				subcommand,
				question,
				provider: extra.provider || null,
				project: extra.project || null,
				session: extra.session || null,
				user: extra.user || null,
				graham_context: extra.graham_context || null,
				project_dir: extra.project_dir || null,
			}),
		});
		const body: any = await created.json();
		if (!body.job_id) {
			return { command: subcommand, success: false, error: body.error || "no job_id" };
		}
		const deadline = Date.now() + HTTP_TIMEOUT_MS;
		while (Date.now() < deadline) {
			const statusRes = await fetch(`${SENIOR_URL}/status/${body.job_id}`);
			const status: any = await statusRes.json();
			if (status.status === "done") {
				return status.result || { command: subcommand, success: false, error: "sin resultado" };
			}
			if (status.status === "error") {
				return { command: subcommand, success: false, error: status.error || "job error" };
			}
			await new Promise((r) => setTimeout(r, HTTP_POLL_MS));
		}
		return { command: subcommand, success: false, error: "HTTP timeout" };
	} catch (e: any) {
		return { command: subcommand, success: false, error: `HTTP consulta fallo: ${e.message || e}` };
	}
}

interface SeniorResult {
	command: string;
	success: boolean;
	provider?: string;
	model?: string;
	fallback_used?: boolean;
	response?: string;
	error?: string;
	project?: string;
	git_branch?: string;
	context_chars?: number;
	context_tokens_approx?: number;
	history_messages?: number;
	timestamp?: string;
}

function runSenior(args: string[], cwd: string): SeniorResult {
		const cliArgs = args.includes("--json") ? [...args] : [...args, "--json"];
		// Resolve senior regardless of the spawning process PATH (subagents may not
		// source bashrc/.profile). SENIOR_CLI_COMMAND can override the default.
		const command = process.env.SENIOR_CLI_COMMAND || "senior";
		// If resolved to the venv console script (not a python -m target), run it
		// directly. If a bare "senior" (PATH lookup), also run directly.
		const commandArgs = command.endsWith("/bin/senior") || command === "senior"
			? cliArgs
			: ["-m", "senior.main", ...cliArgs];

	try {
		const stdout = execFileSync(command, commandArgs, {
			timeout: TIMEOUT_MS,
			cwd,
			encoding: "utf-8",
			stderr: "pipe",
			maxBuffer: 10 * 1024 * 1024,
		});

		try {
			return JSON.parse(stdout) as SeniorResult;
		} catch {
			return {
				command: args[0] || "unknown",
				success: false,
				error: `Failed to parse JSON output. Raw stdout: ${stdout.slice(0, 500)}`,
			};
		}
	} catch (err: any) {
		const stdout = err.stdout || "";
		const stderr = err.stderr || "";

		// Try to parse JSON error from stdout (senior --json outputs errors as JSON too)
		try {
			return JSON.parse(stdout) as SeniorResult;
		} catch {
			return {
				command: args[0] || "unknown",
				success: false,
				error: stderr.trim() || err.message || "Unknown execution error",
			};
		}
	}
}

function formatResult(r: SeniorResult): string {
	if (!r.success) {
		return `Senior CLI error: ${r.error || "unknown error"}`;
	}

	const meta = [
		`Provider: ${r.provider}/${r.model}`,
		r.fallback_used ? " (fallback used)" : "",
		r.project ? ` | Project: ${r.project}` : "",
		r.git_branch ? ` | Branch: ${r.git_branch}` : "",
		r.context_chars ? ` | Context: ${r.context_chars} chars` : "",
		r.context_tokens_approx ? ` (~${r.context_tokens_approx} tokens)` : "",
		r.history_messages ? ` | History: ${r.history_messages} msgs` : "",
	].join("");

	return `${meta}\n\n${r.response || ""}`;
}

// ------------------------------------------------------------------
// Tool definitions
// ------------------------------------------------------------------

const seniorAskTool = defineTool({
	name: "senior_ask",
	label: "Senior Ask",
	description:
		"Consult an external senior advisor (DeepSeek Reasoner / OpenAI) for a second opinion on architecture, debugging, or general questions. Use when you need a different perspective or validation of your approach.",
	parameters: Type.Object({
		question: Type.String({ description: "The question or consultation to ask" }),
		provider: Type.Optional(
			Type.String({ description: "Force provider: deepseek, openai, or anthropic" }),
		),
		project: Type.Optional(
			Type.String({ description: "Project name for multi-turn chat history" }),
		),
		session: Type.Optional(
			Type.String({ description: "Session name within the project (default: 'default')" }),
		),
		user: Type.Optional(
			Type.String({ description: "Identity of the consultant (namespaces chat history)" }),
		),
		project_dir: Type.Optional(
			Type.String({ description: "Root directory of the project for context building" }),
		),
		graham_context: Type.Optional(
			Type.String({ description: "Topic to query in Graham KB and include as background" }),
		),
	}),

	async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
		if (SENIOR_URL) {
			const viaHttp = await httpConsult("ask", params.question, params as HttpExtra);
			if (viaHttp.success) {
				return {
					content: [{ type: "text", text: formatResult(viaHttp) }],
					details: viaHttp,
				};
			}
		}
		const args = ["ask", params.question, "--json"];
		if (params.provider) args.push("--provider", params.provider);
		if (params.project) args.push("--project", params.project);
		if (params.session) args.push("--session", params.session);
		if (params.user) args.push("--user", params.user);
		if (params.project_dir) args.push("--project-dir", params.project_dir);
		if (params.graham_context) args.push("--graham-context", params.graham_context);

		const result = runSenior(args, ctx.cwd);
		return {
			content: [{ type: "text", text: formatResult(result) }],
			details: result,
		};
	},
});

const seniorQuantTool = defineTool({
	name: "senior_quant",
	label: "Senior Quant",
	description:
		"Consult a senior quantitative analyst specialized in BYMA/Merval trading. Use for strategy critique, options pricing, risk management, backtesting methodology, and carry trade analysis.",
	parameters: Type.Object({
		question: Type.String({ description: "The quantitative trading question" }),
		provider: Type.Optional(
			Type.String({ description: "Force provider: deepseek, openai, or anthropic" }),
		),
		project: Type.Optional(
			Type.String({ description: "Project name for multi-turn chat history" }),
		),
		session: Type.Optional(
			Type.String({ description: "Session name within the project (default: 'default')" }),
		),
		user: Type.Optional(
			Type.String({ description: "Identity of the consultant (namespaces chat history)" }),
		),
		project_dir: Type.Optional(
			Type.String({ description: "Root directory of the project for context building" }),
		),
		graham_context: Type.Optional(
			Type.String({ description: "Topic to query in Graham KB and include as background" }),
		),
	}),

	async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
		if (SENIOR_URL) {
			const viaHttp = await httpConsult("quant", params.question, params as HttpExtra);
			if (viaHttp.success) {
				return {
					content: [{ type: "text", text: formatResult(viaHttp) }],
					details: viaHttp,
				};
			}
		}
		const args = ["quant", params.question, "--json"];
		if (params.provider) args.push("--provider", params.provider);
		if (params.project) args.push("--project", params.project);
		if (params.session) args.push("--session", params.session);
		if (params.user) args.push("--user", params.user);
		if (params.project_dir) args.push("--project-dir", params.project_dir);
		if (params.graham_context) args.push("--graham-context", params.graham_context);

		const result = runSenior(args, ctx.cwd);
		return {
			content: [{ type: "text", text: formatResult(result) }],
			details: result,
		};
	},
});

const seniorReviewTool = defineTool({
	name: "senior_review",
	label: "Senior Review",
	description:
		"Ask a senior advisor to critically review a specific file. The file content and project context are automatically included.",
	parameters: Type.Object({
		file_path: Type.String({ description: "Path to the file to review" }),
		provider: Type.Optional(
			Type.String({ description: "Force provider: deepseek, openai, or anthropic" }),
		),
		project: Type.Optional(
			Type.String({ description: "Project name for multi-turn chat history" }),
		),
		session: Type.Optional(
			Type.String({ description: "Session name within the project (default: 'default')" }),
		),
		user: Type.Optional(
			Type.String({ description: "Identity of the consultant (namespaces chat history)" }),
		),
		project_dir: Type.Optional(
			Type.String({ description: "Root directory of the project for context building" }),
		),
		graham_context: Type.Optional(
			Type.String({ description: "Topic to query in Graham KB and include as background" }),
		),
	}),

	async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
		const args = ["review", params.file_path, "--json"];
		if (params.provider) args.push("--provider", params.provider);
		if (params.project) args.push("--project", params.project);
		if (params.session) args.push("--session", params.session);
		if (params.user) args.push("--user", params.user);
		if (params.project_dir) args.push("--project-dir", params.project_dir);
		if (params.graham_context) args.push("--graham-context", params.graham_context);

		const result = runSenior(args, ctx.cwd);
		return {
			content: [{ type: "text", text: formatResult(result) }],
			details: result,
		};
	},
});

const seniorContextTool = defineTool({
	name: "senior_context",
	label: "Senior Context",
	description:
		"Audit what context (files, git diff, token count) would be sent to the senior advisor. Does NOT call any API. Use to check context before consulting.",
	parameters: Type.Object({
		show_diff: Type.Optional(
			Type.Boolean({ description: "Include git diff in the output (default: true)" }),
		),
		project_dir: Type.Optional(
			Type.String({ description: "Root directory of the project for context building" }),
		),
	}),

	async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
		const args = ["context", "--json"];
		if (params.show_diff === false) args.push("--no-diff");
		if (params.project_dir) args.push("--project-dir", params.project_dir);

		const result = runSenior(args, ctx.cwd);
		return {
			content: [{ type: "text", text: formatResult(result) }],
			details: result,
		};
	},
});

const seniorGrahamSearchTool = defineTool({
	name: "senior_graham_search",
	label: "Senior Graham Search",
	description:
		"Search the Graham knowledge base (KB) for trading research, strategies, backtest results, and hypotheses. Returns document metadata (file, commit, date) and snippets. Read-only, no LLM call. Use to find relevant background before consulting senior_ask or senior_quant.",
	parameters: Type.Object({
		tema: Type.String({ description: "Topic to search in the Graham KB (e.g. 'pairs trading', 'GGAL', 'mean reversion')" }),
		estrategia: Type.Optional(
			Type.Boolean({ description: "Search only in strategies + hypotheses + experiments" }),
		),
		proyecto: Type.Optional(
			Type.Boolean({ description: "Search only in results + decisions + logs" }),
		),
		max_results: Type.Optional(
			Type.Number({ description: "Max documents to return (default 10, max 50)" }),
		),
	}),

	async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
		const args = ["graham", params.tema, "--json"];
		if (params.estrategia) args.push("--estrategia");
		if (params.proyecto) args.push("--proyecto");
		if (params.max_results) args.push("--max-results", String(params.max_results));

		const result = runSenior(args, ctx.cwd);
		return {
			content: [{ type: "text", text: formatResult(result) }],
			details: result,
		};
	},
});

// ------------------------------------------------------------------
// Extension entry point
// ------------------------------------------------------------------

export default function (pi: ExtensionAPI) {
	pi.registerTool(seniorAskTool);
	pi.registerTool(seniorQuantTool);
	pi.registerTool(seniorReviewTool);
	pi.registerTool(seniorContextTool);
	pi.registerTool(seniorGrahamSearchTool);

	// Register /senior command for quick access
	pi.registerCommand("senior", {
		description: "Consult senior advisor (usage: /senior <question>)",
		handler: async (args, ctx) => {
			if (!args) {
				ctx.ui.notify(
					"Usage: /senior <question>\n" +
					"  /senior quant <trading question>\n" +
					"  /senior review <file path>\n" +
					"  /senior context\n" +
					"  /senior graham <topic>",
					"info",
				);
				return;
			}

			const parts = args.split(/\s+/);
			const subcommand = parts[0];
			const rest = parts.slice(1).join(" ");

			let cliArgs: string[];
			if (subcommand === "quant") {
				cliArgs = ["quant", rest, "--json"];
			} else if (subcommand === "review") {
				cliArgs = ["review", rest, "--json"];
			} else if (subcommand === "context") {
				cliArgs = ["context", "--json", "--no-diff"];
			} else if (subcommand === "graham") {
				cliArgs = ["graham", rest, "--json"];
			} else {
				cliArgs = ["ask", args, "--json"];
			}

			ctx.ui.notify("Consulting senior advisor...", "info");

			const result = runSenior(cliArgs, ctx.cwd);

			if (result.success) {
				ctx.ui.notify(
					`Senior (${result.provider}/${result.model}) responded`,
					"info",
				);
			} else {
				ctx.ui.notify(`Senior error: ${result.error}`, "error");
			}
		},
	});

	// Notify on load
	pi.on("session_start", async (_event, ctx) => {
		if (ctx.hasUI) {
			ctx.ui.notify(
					"Senior CLI extension loaded — tools: senior_ask, senior_quant, senior_review, senior_context, senior_graham_search",
					"info",
			);
		}
	});
}

// Self-contained on purpose: a plugin tool must not import a sibling file (the native engine imports this file and calls main).
import { spawnSync } from "node:child_process";

const SENSOR_ID = "ledger-write";
const COMMAND_TIMEOUT_MS = 60_000;
// AI-DLC records exit code 127 as a pass for a tool that is not installed.
const EXIT_NOT_INSTALLED = 127;

interface Result {
  pass: boolean;
  findings: string[];
  findings_count: number;
}

interface Flags {
  outputPath?: string;
}

interface Reason {
  kind?: string;
  parent?: string;
  role?: string;
  path?: string;
  recorded_commit?: string | null;
  recorded_text?: string | null;
  current_text?: string | null;
  ancestor?: string;
}

interface Mark {
  uid: string;
  origin?: string;
  unit?: string;
  kind?: string;
  reasons?: Reason[];
}

interface Report {
  kind: string;
  uid?: string;
  detail?: string;
}

type Step = { ok: true; stdout: string } | { ok: false; notInstalled: boolean; message: string };

const failed = (message: string): Result => ({ pass: false, findings: [message], findings_count: 1 });

function parseFlags(argv: string[]): Flags {
  const out: Flags = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--output-path") out.outputPath = argv[++i];
  }
  return out;
}

const oneLine = (text: unknown): string => String(text).split(/\s+/).filter(Boolean).join(" ");

export function recordDirOf(outputPath: string): string | undefined {
  const normalized = outputPath.replace(/\\/g, "/");
  const match = /(?:^|\/)aidlc\/spaces\/[^/]+\/intents\/[^/]+(?=\/|$)/.exec(normalized);
  if (!match) return undefined;
  return normalized.slice(0, match.index + match[0].length);
}

function isEngineInternal(outputPath: string): boolean {
  const normalized = outputPath.replace(/\\/g, "/");
  return /(?:^|\/)(?:\.aidlc-engine|audit)\//.test(normalized);
}

function runLedger(args: string[]): Step {
  const child = spawnSync("ledger", args, { encoding: "utf8", timeout: COMMAND_TIMEOUT_MS });
  if (child.error) {
    const code = (child.error as NodeJS.ErrnoException).code;
    if (code === "ENOENT") return { ok: false, notInstalled: true, message: "ledger が入っていない" };
    if (code === "ETIMEDOUT") return { ok: false, notInstalled: false, message: `ledger ${args.join(" ")} が ${COMMAND_TIMEOUT_MS / 1000} 秒で終わらなかった` };
    return { ok: false, notInstalled: false, message: `ledger ${args.join(" ")} を起動できなかった: ${child.error.message}` };
  }
  if (child.status !== 0) {
    const detail = oneLine(child.stderr || child.stdout || `終了コード ${child.status}`);
    return { ok: false, notInstalled: false, message: `ledger ${args.join(" ")} が失敗した: ${detail}` };
  }
  return { ok: true, stdout: child.stdout };
}

const MARK_LABELS: Record<string, string> = { "premise-revised": "前提が改定された", "upstream-overturned": "上位が覆った" };

function reasonText(reason: Reason): string {
  if (reason.kind === "premise-revised") {
    const head = `前提が改定された: ${reason.parent}（${reason.role ?? ""}）`;
    if (reason.path !== undefined) {
      const commit = reason.recorded_commit ? `記録した時点のコミット ${reason.recorded_commit}` : "記録した時点のコミットの記録なし";
      return `${head}文書 ${reason.path}（${commit}）`;
    }
    const recorded = reason.recorded_text == null ? "（経緯のログに記録がありません）" : oneLine(reason.recorded_text);
    const current = reason.current_text == null ? "（取得できません）" : oneLine(reason.current_text);
    return `${head} 記録した時点: 「${recorded}」 現在: 「${current}」`;
  }
  return `上位が覆った: ${reason.ancestor}`;
}

function markLine(mark: Mark): string {
  const head = `覆った（${MARK_LABELS[mark.kind] ?? mark.kind}）: ${mark.uid} [${mark.origin || "出所なし"}・${mark.unit}]`;
  const reasons = (mark.reasons ?? []).map(reasonText);
  return reasons.length > 0 ? `${head} ${reasons.join(" / ")}` : head;
}

function reportLine(report: Report): string {
  const subject = report.uid ? `${report.uid} ` : "";
  return `報告（${report.kind}）: ${subject}${oneLine(report.detail ?? "")}`;
}

function print(result: Result): void {
  process.stdout.write(`${JSON.stringify(result)}\n`);
}

export function main(argv: string[]): void {
  const flags = parseFlags(argv);
  if (!flags.outputPath) {
    print({ pass: true, findings: [`${SENSOR_ID}: --output-path が指定されていないので、記録も検査も行っていない`], findings_count: 0 });
    return;
  }
  if (isEngineInternal(flags.outputPath)) {
    print({ pass: true, findings: [], findings_count: 0 });
    return;
  }

  const commands: string[][] = [];
  const record = recordDirOf(flags.outputPath);
  if (record) commands.push(["aidlc", "import", "--record", record]);
  commands.push(["import"], ["check", "--json"]);

  let checkOutput = "";
  for (const args of commands) {
    const step = runLedger(args);
    if (!step.ok) {
      if (step.notInstalled) {
        process.exitCode = EXIT_NOT_INSTALLED;
      } else {
        print(failed(step.message));
      }
      return;
    }
    if (args[0] === "check") checkOutput = step.stdout;
  }

  let parsed: { marks?: Mark[]; reports?: Report[] };
  try {
    parsed = JSON.parse(checkOutput);
  } catch {
    print(failed("ledger check --json の出力をJSONとして取得できなかった"));
    return;
  }
  const findings = [...(parsed.marks ?? []).map(markLine), ...(parsed.reports ?? []).map(reportLine)];
  print({ pass: findings.length === 0, findings, findings_count: findings.length });
}

if (import.meta.main) main(process.argv.slice(2));

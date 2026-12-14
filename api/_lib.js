// 대화창 수정 서버 공용 함수
// 키는 Vercel 환경 변수에만 둔다: OPENAI_API_KEY, GITHUB_TOKEN
// 고칠 수 있는 파일은 화면 코드 docs/index.html 하나로 고정한다 (데이터 수집 코드·자동 실행 설정은 대화창으로 못 고침)

export const REPO = process.env.REPO || "min190410/tradinghelp";
export const BRANCH = process.env.BRANCH || "main";
export const FILE = "docs/index.html";
export const MODEL = process.env.OPENAI_MODEL || "gpt-6.2-sol";
export const MARK_START = "<!-- chat:start -->";
export const MARK_END = "<!-- chat:end -->";

export function cors(req, res) {
  const allow = process.env.ALLOW_ORIGIN || "*";
  const origin = req.headers.origin || "";
  const ok = allow === "*" || allow.split(",").map((s) => s.trim()).includes(origin);
  res.setHeader("Access-Control-Allow-Origin", ok ? (allow === "*" ? "*" : origin) : "null");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  res.setHeader("Vary", "Origin");
  if (req.method === "OPTIONS") {
    res.status(204).end();
    return false;
  }
  if (req.method !== "POST") {
    res.status(405).json({ error: "POST만 받아요." });
    return false;
  }
  return true;
}

async function gh(path, opts = {}) {
  const token = process.env.GITHUB_TOKEN;
  if (!token) throw new Error("서버에 GITHUB_TOKEN이 없어요.");
  const r = await fetch(`https://api.github.com${path}`, {
    ...opts,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      ...(opts.headers || {}),
    },
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(`깃허브 ${r.status}: ${body.message || ""}`);
    e.status = r.status;
    throw e;
  }
  return body;
}

export async function readFile(ref = BRANCH) {
  const b = await gh(`/repos/${REPO}/contents/${FILE}?ref=${encodeURIComponent(ref)}`);
  return { text: Buffer.from(b.content, "base64").toString("utf8"), sha: b.sha };
}

export async function writeFile(text, sha, message) {
  const b = await gh(`/repos/${REPO}/contents/${FILE}`, {
    method: "PUT",
    body: JSON.stringify({
      message,
      content: Buffer.from(text, "utf8").toString("base64"),
      sha,
      branch: BRANCH,
      committer: { name: "site-chat", email: "site-chat@users.noreply.github.com" },
    }),
  });
  return { commit: b.commit && b.commit.sha, url: b.commit && b.commit.html_url };
}

export async function fileHistory(n = 5) {
  return gh(`/repos/${REPO}/commits?path=${encodeURIComponent(FILE)}&sha=${BRANCH}&per_page=${n}`);
}

export function chatBlock(text) {
  const a = text.indexOf(MARK_START);
  const b = text.indexOf(MARK_END);
  return a >= 0 && b > a ? text.slice(a, b + MARK_END.length) : null;
}

// 고친 결과가 사이트를 망가뜨리지 않는지 기본 검사
export function validate(before, after) {
  const errs = [];
  if (after.length > 600000) errs.push("파일이 너무 커졌어요.");
  if (!/<!DOCTYPE html>/i.test(after)) errs.push("HTML 시작 선언이 사라졌어요.");
  if (!/fetch\(\s*["'`]report\.json/.test(after)) errs.push("매일 데이터를 읽는 부분(report.json)이 사라졌어요.");
  if (chatBlock(before) !== chatBlock(after)) errs.push("대화창 부분은 고칠 수 없어요.");
  const opens = (after.match(/<script\b/gi) || []).length;
  const closes = (after.match(/<\/script>/gi) || []).length;
  if (opens !== closes) errs.push("스크립트 태그 짝이 맞지 않아요.");
  const hosts = [...after.matchAll(/<script[^>]+src=["']https?:\/\/([^/"']+)/gi)].map((m) => m[1]);
  const bad = hosts.filter((h) => !["cdn.jsdelivr.net", "cdnjs.cloudflare.com"].includes(h));
  if (bad.length) errs.push(`허용되지 않은 외부 스크립트: ${bad.join(", ")}`);
  return errs;
}

export function applyEdits(text, edits) {
  let out = text;
  for (const [i, e] of edits.entries()) {
    if (typeof e.old !== "string" || typeof e.new !== "string" || !e.old) throw new Error(`${i + 1}번째 수정의 형식이 잘못됐어요.`);
    const n = out.split(e.old).length - 1;
    if (n !== 1) throw new Error(`${i + 1}번째 수정 자리를 ${n === 0 ? "찾지 못했어요" : "하나로 특정하지 못했어요"}.`);
    out = out.replace(e.old, () => e.new);
  }
  return out;
}

const SYSTEM = `당신은 외국인 선물·옵션 대시보드(한 파일짜리 HTML: CSS·HTML·JS가 모두 들어 있음)를 고치는 프런트엔드 개발자입니다.
사용자는 비개발자이고 한국어로 요청합니다. 현재 파일 전체가 주어집니다.

반드시 JSON 하나로만 답합니다:
{"reply": "무엇을 바꿨는지 또는 질문에 대한 답(한국어, 친절한 해요체, 3문장 이내)", "edits": [{"old": "파일에 있는 정확한 원문", "new": "바꿀 내용"}]}

규칙
- edits의 old는 현재 파일에 정확히 한 번만 나오는 문자열이어야 합니다. 공백·줄바꿈까지 그대로 복사하고, 한 번만 나오도록 앞뒤를 충분히 포함합니다.
- 고칠 필요가 없는 질문이면 edits를 빈 배열로 둡니다. 요청이 모호하면 edits 없이 reply로 짧게 되묻습니다.
- ${MARK_START} 와 ${MARK_END} 사이(대화창)는 절대 건드리지 않습니다.
- 데이터는 fetch('report.json')으로 읽습니다. 이 구조와 report.json의 키 이름은 바꾸지 않습니다(데이터는 서버가 매일 새로 만듭니다).
- 디자인 원칙(사용자가 따로 바꾸라고 하지 않는 한 유지): 다크 모드, 글래스모피즘, 에디토리얼·미니멀·quiet luxury, 글꼴은 Pretendard만, 색은 배경을 빼면 흰색·무채색·네온 퍼플 #BC4BFF만, 형광펜 효과는 둥근 모서리 없이 반투명 보라 + 왼쪽 보라 막대, 표는 둥근 모서리 없음, 화면에 사용법 설명 문구를 넣지 않음, 노트북과 휴대폰 모두에서 잘리거나 겹치지 않는 반응형.
- 숫자와 단위 '계약' 사이에는 빈칸을 둡니다.
- 외부 스크립트는 cdn.jsdelivr.net, cdnjs.cloudflare.com만 씁니다.`;

export async function askModel(fileText, message, history) {
  const key = process.env.OPENAI_API_KEY;
  if (!key) throw new Error("서버에 OPENAI_API_KEY가 없어요.");
  const msgs = [{ role: "system", content: SYSTEM }, { role: "user", content: "현재 파일:\n" + fileText }];
  for (const h of (history || []).slice(-8)) {
    if (h && (h.role === "user" || h.role === "assistant") && typeof h.content === "string") {
      msgs.push({ role: h.role, content: h.content.slice(0, 2000) });
    }
  }
  msgs.push({ role: "user", content: message });
  const r = await fetch("https://api.openai.com/v1/chat/completions", {
    method: "POST",
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: JSON.stringify({ model: MODEL, messages: msgs, response_format: { type: "json_object" }, max_completion_tokens: 16000 }),
  });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`AI ${r.status}: ${(b.error && b.error.message) || ""}`);
  const txt = b.choices && b.choices[0] && b.choices[0].message && b.choices[0].message.content;
  let out;
  try {
    out = JSON.parse(txt);
  } catch {
    throw new Error("AI 답을 읽지 못했어요. 다시 말해 주세요.");
  }
  return { reply: String(out.reply || ""), edits: Array.isArray(out.edits) ? out.edits : [] };
}

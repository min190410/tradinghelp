import { cors, readFile, writeFile, askModel, applyEdits, validate } from "./_lib.js";

// 대화창 요청 → AI가 화면 코드 수정안 작성 → 검사 → 깃허브에 저장(1~2분 뒤 사이트 반영)
export default async function handler(req, res) {
  if (!cors(req, res)) return;
  try {
    const body = typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {};
    const message = String(body.message || "").trim().slice(0, 1500);
    if (!message) return res.status(400).json({ error: "요청 내용을 적어 주세요." });
    const history = Array.isArray(body.history) ? body.history : [];

    const cur = await readFile();
    let ans = await askModel(cur.text, message, history);
    if (!ans.edits.length) return res.json({ reply: ans.reply, changed: false });

    let next;
    try {
      next = applyEdits(cur.text, ans.edits);
    } catch (e) {
      // 수정 자리를 못 찾으면 한 번만 다시 시켜 본다
      ans = await askModel(cur.text, `${message}\n\n(직전 수정안이 실패했어요: ${e.message} old는 파일에서 정확히 한 번 나오는 원문을 그대로 복사해 주세요.)`, history);
      if (!ans.edits.length) return res.json({ reply: ans.reply, changed: false });
      next = applyEdits(cur.text, ans.edits);
    }
    const errs = validate(cur.text, next);
    if (errs.length) return res.json({ reply: `이 수정은 사이트를 망가뜨릴 수 있어 저장하지 않았어요. ${errs.join(" ")}`, changed: false });
    if (next === cur.text) return res.json({ reply: ans.reply, changed: false });

    const saved = await writeFile(next, cur.sha, `채팅 수정: ${message.replace(/\s+/g, " ").slice(0, 60)}`);
    return res.json({ reply: ans.reply, changed: true, commit: saved.commit, url: saved.url });
  } catch (e) {
    const msg = e.status === 409 ? "다른 사람이 방금 사이트를 고쳤어요. 한 번 더 말해 주세요." : e.message;
    return res.status(200).json({ reply: msg, changed: false, error: true });
  }
}

import { cors, readFile, writeFile, fileHistory, chatBlock, validate } from "./_lib.js";

// 화면 코드를 바로 앞 버전으로 되돌린다 (되돌리기도 기록으로 남아 다시 되돌릴 수 있음)
export default async function handler(req, res) {
  if (!cors(req, res)) return;
  try {
    const hist = await fileHistory(2);
    if (!Array.isArray(hist) || hist.length < 2) return res.json({ reply: "되돌릴 이전 버전이 없어요.", changed: false });
    const cur = await readFile();
    const prev = await readFile(hist[1].sha);
    let text = prev.text;
    // 대화창 부분은 항상 지금 것을 유지
    const nowBlock = chatBlock(cur.text);
    const oldBlock = chatBlock(text);
    if (nowBlock && oldBlock) text = text.replace(oldBlock, () => nowBlock);
    const errs = validate(cur.text, text);
    if (errs.length) return res.json({ reply: `되돌릴 수 없어요. ${errs.join(" ")}`, changed: false });
    const saved = await writeFile(text, cur.sha, `채팅 되돌리기: ${String(hist[0].commit && hist[0].commit.message || "").split("\n")[0].slice(0, 60)}`);
    return res.json({ reply: "바로 앞 버전으로 되돌렸어요. 1~2분 뒤 새로고침하면 보여요.", changed: true, commit: saved.commit });
  } catch (e) {
    return res.status(200).json({ reply: e.status === 409 ? "다른 사람이 방금 고쳤어요. 다시 눌러 주세요." : e.message, changed: false, error: true });
  }
}

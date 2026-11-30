// AI の代わり。画面とサーバーの動作確認用で、決まった文を少しずつ返す。本番では使わない。
export function mockClient({ text = "流れが変わる節目のしるし\n\nこれはモックの読み解きです。本物のAIは使っていません。\n\n出た結果は、いまの状況を落ち着いて見直す時だと告げています。\n\n今日の一歩: 机の上をひとつ片づける。", stopReason = "end_turn", fail = null, onParams = () => {} } = {}) {
  const stream = (params) => {
    onParams(params);
    const parts = text.match(/[\s\S]{1,12}/g) || [];
    return {
      async *[Symbol.asyncIterator]() {
        if (fail) throw fail;
        yield { type: "content_block_start", content_block: { type: "thinking" } };
        for (const p of parts) { await new Promise((r) => setTimeout(r, 15)); yield { type: "content_block_delta", delta: { type: "text_delta", text: p } }; }
      },
      finalMessage: async () => ({ stop_reason: stopReason }),
      abort() {},
    };
  };
  return { messages: { stream }, beta: { messages: { stream } } };
}

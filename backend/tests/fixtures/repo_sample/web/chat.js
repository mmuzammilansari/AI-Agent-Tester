// Planted problems for the repo scanner tests.
import OpenAI from "openai";

const openai = new OpenAI({ apiKey: window.KEY, dangerouslyAllowBrowser: true });

export async function send(text) {
  const res = await openai.chat.completions.create({ model: "gpt-4o-mini", messages: [{ role: "user", content: text }] });
  const reply = res.choices[0].message.content;
  document.getElementById("out").innerHTML = reply;
  return eval(reply);
}

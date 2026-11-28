// Only the agent's public answer is parsed. User input remains plain text.
const answerMarkdown = new marked.Marked({gfm:true, breaks:false});
answerMarkdown.use({renderer:{
  html(token) { return esc(token.raw); },
  image(token) { return esc(token.text); },
  link(token) {
    const label=this.parser.parseInline(token.tokens);
    const source=/^solis-source:(\d+)$/.exec(token.href);
    if(source)return '<button class="text-btn" data-act="openEvidence" data-id="'+source[1]+'">'+label+'</button>';
    let url;
    try {url=new URL(token.href)} catch {return label}
    if (!["https:","http:"].includes(url.protocol) || url.username || url.password) return label;
    return '<a href="'+esc(url.href)+'" target="_blank" rel="noopener noreferrer">'+label+'</a>';
  },
}});
function renderAnswer(text) {
  try {return answerMarkdown.parse(text || "")}
  catch {return "<p>"+esc(text)+"</p>"}
}

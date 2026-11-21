const diagrams = document.querySelectorAll(".mermaid");
if (diagrams.length) {
  const { default: mermaid } = await import(
    "https://cdn.jsdelivr.net/npm/mermaid@11.12.0/dist/mermaid.esm.min.mjs"
  );
  mermaid.initialize({ startOnLoad: false });
  await mermaid.run({ nodes: diagrams });
}

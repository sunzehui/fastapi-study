(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.SseParser = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  function createSseParser(onEvent) {
    let buffer = "";

    function handleBlock(block) {
      const data = [];
      for (const rawLine of block.split("\n")) {
        if (!rawLine.startsWith("data:")) continue;
        const value = rawLine.slice(5);
        data.push(value.startsWith(" ") ? value.slice(1) : value);
      }
      if (data.length) onEvent(data.join("\n"));
    }

    return {
      push(chunk) {
        buffer = (buffer + chunk.replace(/\r/g, "")).replace(/^\n+/, "");
        let index;
        while ((index = buffer.indexOf("\n\n")) !== -1) {
          handleBlock(buffer.slice(0, index));
          buffer = buffer.slice(index + 2);
        }
      },
    };
  }

  return { createSseParser };
});
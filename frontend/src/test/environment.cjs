// jsdom, plus Node's fetch, Request/Response and streams, so tests can stub fetch.
const JSDOMEnvironment = require("jest-environment-jsdom").default;

const NODE_GLOBALS = [
  "TextDecoder", "TextEncoder", "TextDecoderStream", "TextEncoderStream", "ReadableStream",
  "TransformStream", "WritableStream", "Blob", "Headers", "Request", "Response", "fetch",
  "AbortController", "AbortSignal", "structuredClone", "URL", "URLSearchParams", "BroadcastChannel",
];

class AppTestEnvironment extends JSDOMEnvironment {
  constructor(...args) {
    super(...args);
    for (const name of NODE_GLOBALS) this.global[name] = globalThis[name];
  }
}

module.exports = AppTestEnvironment;

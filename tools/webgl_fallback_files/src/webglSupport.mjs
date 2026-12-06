// WebGL2 is required by the installed Three.js renderer.
// Never mount a react-three-fiber Canvas if the browser cannot create a context.
export function detectWebGL2(createCanvas = () => document.createElement('canvas')) {
  try {
    const canvas = createCanvas();
    const context = canvas?.getContext?.('webgl2');
    if (!context) return false;
    // A temporary context was created solely for capability detection.
    context.getExtension?.('WEBGL_lose_context')?.loseContext?.();
    return true;
  } catch {
    return false;
  }
}

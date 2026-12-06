import React from 'react';

// Catch React render errors so the dashboard never fails silently.
export default class UiErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('ORBITGUARD UI render error:', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const message = this.state.error?.message || String(this.state.error);
    return (
      <main style={{ minHeight: '100vh', background: '#071923', color: '#e7f1f5', padding: '48px 24px', fontFamily: 'system-ui, sans-serif' }}>
        <div style={{ maxWidth: 800, margin: '0 auto' }}>
          <h1 style={{ color: '#70e1d6' }}>ORBITGUARD encountered a dashboard error</h1>
          <p>Your FastAPI service and SQLite data have not been changed by this screen error.</p>
          <p style={{ fontWeight: 600 }}>Error message:</p>
          <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', padding: 20, background: '#132f3b', borderRadius: 10, border: '1px solid #44616b' }}>{message}</pre>
          <p>Copy the error message into ChatGPT. For additional details, press F12 and open Console.</p>
          <button type="button" onClick={() => window.location.reload()} style={{ background: '#54ccba', color: '#06222a', border: 0, borderRadius: 8, padding: '12px 18px', fontWeight: 700, cursor: 'pointer' }}>Reload dashboard</button>
        </div>
      </main>
    );
  }
}

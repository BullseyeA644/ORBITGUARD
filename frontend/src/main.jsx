import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import UiErrorBoundary from './UiErrorBoundary.jsx';
import './styles.css';

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <UiErrorBoundary>
      <App />
    </UiErrorBoundary>
  </React.StrictMode>
);

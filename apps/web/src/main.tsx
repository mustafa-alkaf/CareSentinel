import React from 'react';
import ReactDOM from 'react-dom/client';
import { AuthProvider } from 'react-oidc-context';
import { PrimeReactProvider } from 'primereact/api';
import { ConfirmDialog } from 'primereact/confirmdialog';
import { Toast } from 'primereact/toast';
import 'primereact/resources/themes/lara-light-teal/theme.css';
import 'primeicons/primeicons.css';
import './styles/app.css';
import { App } from './app/App';
import { ACCESSIBILITY_PT } from './app/primereact-accessibility';
import { oidcConfig } from './auth/config';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthProvider {...oidcConfig}>
      <PrimeReactProvider value={{ ripple: true, inputStyle: 'outlined', pt: ACCESSIBILITY_PT }}>
        <Toast />
        <ConfirmDialog />
        <App />
      </PrimeReactProvider>
    </AuthProvider>
  </React.StrictMode>,
);

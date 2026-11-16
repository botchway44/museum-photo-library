import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import {BrowserRouter} from 'react-router';
import {LinkProvider} from '@astryxdesign/core/Link';
import {AuthProvider} from './auth/AuthContext';
import {ThemeProvider} from './theme/ThemeProvider';
import {AppRoutes} from './App';
import {AppLink, BASENAME} from './layout/AppLink';
import './styles/layer-slide-rules.css';
import './styles/app.css';
import './styles/motion.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <LinkProvider component={AppLink}>
        <BrowserRouter basename={BASENAME}>
          <AuthProvider>
            <AppRoutes />
          </AuthProvider>
        </BrowserRouter>
      </LinkProvider>
    </ThemeProvider>
  </StrictMode>,
);

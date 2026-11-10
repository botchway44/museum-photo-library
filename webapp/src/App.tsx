import {Route, Routes} from 'react-router';
import {PublicOnly, RequireAuth} from './auth/AuthContext';
import {ShellDataProvider} from './data/ShellData';
import {Shell} from './layout/Shell';
import {ChangePassword} from './pages/ChangePassword';
import {Help} from './pages/Help';
import {Home} from './pages/Home';
import {Login} from './pages/Login';
import {NotFound} from './pages/NotFound';

/** Routes (paths are relative to the /app base). Screens not migrated yet are not routes: the menu links to their classic pages. */
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<PublicOnly />}>
        <Route path="/login" element={<Login />} />
      </Route>
      <Route element={<RequireAuth />}>
        <Route element={<ShellDataProvider><Shell /></ShellDataProvider>}>
          <Route index element={<Home />} />
          <Route path="/help" element={<Help />} />
          <Route path="/password" element={<ChangePassword />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Route>
    </Routes>
  );
}

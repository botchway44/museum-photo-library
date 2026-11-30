import {Navigate, Route, Routes, useLocation} from 'react-router';
import {PublicOnly, RequireAuth} from './auth/AuthContext';
import {ShellDataProvider} from './data/ShellData';
import {Shell} from './layout/Shell';
import {ChangePassword} from './pages/ChangePassword';
import {Help} from './pages/Help';
import {Home} from './pages/Home';
import {Tasks} from './pages/Tasks';
import {Login} from './pages/Login';
import {NotFound} from './pages/NotFound';
import {ReviewScreen} from './review/ReviewScreen';
import {BrowseScreen} from './explore/BrowseScreen';
import {GraphScreen} from './explore/GraphScreen';
import {PhotoScreen} from './explore/PhotoScreen';
import {FamilyScreen} from './trees/FamilyScreen';
import {AnnotateScreen} from './annotate/AnnotateScreen';
import {TeamScreen} from './admin/TeamScreen';
import {AdminScreen} from './admin/AdminScreen';
import {Policy} from './pages/Policy';
import {FindFacesScreen} from './findfaces/FindFacesScreen';

/** An old Picture tree address keeps its root (?root=...) on the new tab. */
function RedirectPicture() { const l = useLocation(); return <Navigate to={'/family/picture' + l.search} replace />; }

/** Routes (paths are relative to the /app base). Every screen of the site is here; the old page addresses are redirected by the server. */
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<PublicOnly />}>
        <Route path="/login" element={<Login />} />
      </Route>
      <Route element={<RequireAuth />}>
        <Route element={<ShellDataProvider><Shell /></ShellDataProvider>}>
          <Route index element={<Home />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/help" element={<Help />} />
          <Route path="/review/:task?" element={<ReviewScreen />} />
          <Route path="/browse" element={<BrowseScreen />} />
          <Route path="/photo/:id" element={<PhotoScreen />} />
          <Route path="/graph" element={<GraphScreen />} />
          <Route path="/family/:tab?" element={<FamilyScreen />} />
          <Route path="/hierarchy" element={<Navigate to="/family/hierarchy" replace />} />
          <Route path="/picturetree" element={<RedirectPicture />} />
          <Route path="/annotate" element={<AnnotateScreen />} />
          <Route path="/policy" element={<Policy />} />
          <Route path="/team" element={<TeamScreen />} />
          <Route path="/admin" element={<AdminScreen />} />
          <Route path="/findfaces" element={<FindFacesScreen />} />
          <Route path="/password" element={<ChangePassword />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Route>
    </Routes>
  );
}

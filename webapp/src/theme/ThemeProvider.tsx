import {createContext, useCallback, useContext, useMemo, useState, type ReactNode} from 'react';
import {Theme} from '@astryxdesign/core/theme';
import {appTheme, loadMode, saveMode, type Mode} from './index';

interface ModeValue {
  mode: Mode;
  setMode(m: Mode): void;
}
const Ctx = createContext<ModeValue>({mode: 'system', setMode: () => {}});
export const useThemeMode = () => useContext(Ctx);

export function ThemeProvider({children, initial}: {children: ReactNode; initial?: Mode}) {
  const [mode, setModeState] = useState<Mode>(() => initial ?? loadMode());
  const setMode = useCallback((m: Mode) => { setModeState(m); saveMode(m); }, []);
  const value = useMemo(() => ({mode, setMode}), [mode, setMode]);
  return (
    <Ctx.Provider value={value}>
      <Theme theme={appTheme} mode={mode}>{children}</Theme>
    </Ctx.Provider>
  );
}

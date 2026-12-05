import { useEffect, useState } from "react";
import { AppShell } from "./components/AppShell";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { LibraryPage } from "./pages/LibraryPage";
import { CommandPalette } from "./components/CommandPalette";
import { BookmarksPage } from "./pages/BookmarksPage";
import { LearningPage } from "./pages/LearningPage";
import { LessonPage } from "./pages/LessonPage";
import { ReaderPage } from "./pages/ReaderPage";
import { SearchPage } from "./pages/SearchPage";
import { PrefsProvider } from "./lib/prefs";
import { useRoute } from "./lib/router";

export default function App() {
  const route = useRoute();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((open) => !open);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <PrefsProvider>
      <AppShell active={route.name === "lesson" ? "learning" : route.name} onOpenSettings={() => setSettingsOpen(true)} onOpenPalette={() => setPaletteOpen(true)}>
        {route.name === "library" && <LibraryPage />}
        {route.name === "reader" && <ReaderPage key={route.bookId} bookId={route.bookId} page={route.page} lessonId={route.lessonId} />}
        {route.name === "search" && <SearchPage initialQuery={route.q} />}
        {route.name === "bookmarks" && <BookmarksPage />}
        {route.name === "learning" && <LearningPage />}
        {route.name === "lesson" && <LessonPage key={route.id} lessonId={route.id} />}
      </AppShell>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <SettingsDrawer open={settingsOpen} onOpenChange={setSettingsOpen} />
    </PrefsProvider>
  );
}

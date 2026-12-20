import { useState } from "react";
import { AppShell } from "./components/AppShell";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { LibraryPage } from "./pages/LibraryPage";
import { BookmarksPage } from "./pages/BookmarksPage";
import { GoldenPage } from "./pages/GoldenPage";
import { LearningPage } from "./pages/LearningPage";
import { LessonPage } from "./pages/LessonPage";
import { ReaderPage } from "./pages/ReaderPage";
import { SearchPage } from "./pages/SearchPage";
import { AddBooksPage } from "./pages/AddBooksPage";
import { PrefsProvider } from "./lib/prefs";
import { useRoute } from "./lib/router";

export default function App() {
  const route = useRoute();
  const [settingsOpen, setSettingsOpen] = useState(false);


  return (
    <PrefsProvider>
      <AppShell active={route.name === "lesson" ? "learning" : route.name} onOpenSettings={() => setSettingsOpen(true)}>
        {route.name === "library" && <LibraryPage />}
        {route.name === "reader" && <ReaderPage key={route.bookId} bookId={route.bookId} page={route.page} lessonId={route.lessonId} />}
        {route.name === "search" && <SearchPage initialQuery={route.q} />}
        {route.name === "bookmarks" && <BookmarksPage />}
        {route.name === "learning" && <LearningPage />}
        {route.name === "upload" && <AddBooksPage />}
        {route.name === "golden" && <GoldenPage selectedId={route.id} />}
        {route.name === "lesson" && <LessonPage key={route.id} lessonId={route.id} />}
      </AppShell>
      <SettingsDrawer open={settingsOpen} onOpenChange={setSettingsOpen} />
    </PrefsProvider>
  );
}

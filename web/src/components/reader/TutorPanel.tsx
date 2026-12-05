import * as Tabs from "@radix-ui/react-tabs";
import { AskTab } from "./AskTab";
import { ExplainTab } from "./ExplainTab";
import { NoteTab } from "./NoteTab";
import { useT } from "../../lib/prefs";

const TRIGGER =
  "border-b-2 border-transparent px-3 py-2 text-sm text-muted hover:text-fg data-[state=active]:border-accent data-[state=active]:text-fg";

export function TutorPanel(props: { bookId: string; page: number; note: string }) {
  const t = useT();
  return (
    <section aria-label={t("Репетитор")} className="border-t border-line px-5 pb-10 lg:border-t-0 lg:border-l">
      <Tabs.Root defaultValue="explain">
        <Tabs.List className="sticky top-0 z-10 -mx-5 mb-4 flex gap-1 border-b border-line bg-bg px-4 pt-3" aria-label={t("Разделы репетитора")}>
          <Tabs.Trigger value="explain" className={TRIGGER}>{t("Объяснение")}</Tabs.Trigger>
          <Tabs.Trigger value="ask" className={TRIGGER}>{t("Вопросы")}</Tabs.Trigger>
          <Tabs.Trigger value="note" className={TRIGGER}>{t("Заметка и конспект")}</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="explain"><ExplainTab key={`${props.bookId}:${props.page}`} bookId={props.bookId} page={props.page} /></Tabs.Content>
        <Tabs.Content value="ask"><AskTab key={`${props.bookId}:${props.page}`} bookId={props.bookId} page={props.page} /></Tabs.Content>
        <Tabs.Content value="note"><NoteTab key={`${props.bookId}:${props.page}`} bookId={props.bookId} page={props.page} initial={props.note} /></Tabs.Content>
      </Tabs.Root>
    </section>
  );
}

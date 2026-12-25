import cardamom from "../assets/cardamom.webp";
import mortar from "../assets/mortar.webp";

const SHOTS = [
  { theme: "light", src: cardamom, by: "Sonika Agarwal", href: "https://unsplash.com/photos/green-leaves-on-gray-round-bowl-Xb6ScRDfuGo", at: "62% 40%" },
  { theme: "dark", src: mortar, by: "Pranjall Kumar", href: "https://unsplash.com/photos/brown-wooden-round-bowl-on-brown-wooden-table-EUS8zqR_KlI", at: "30% 40%" },
];

/** Raw spices, for mood only, on screens that are not about one dish. Pictures of dishes are in DishPhoto.
 *  Both themes are in the page, so the theme reveal uncovers a picture that is already loaded. */
export function Photo({ className = "", flush }: { className?: string; flush?: boolean }) {
  return <>{SHOTS.map((s) => (
    <figure key={s.theme} data-shot={s.theme} className={className}>
      <div className="h-full min-h-0 flex flex-col">
        <img src={s.src} alt="" width={1100} height={720} decoding="async" className={`flex-1 min-h-0 w-full object-cover bg-raise2 ${flush ? "rounded-tl-lg" : "rounded-lg"}`} style={{ objectPosition: s.at }} />
        <figcaption className={`text-xs text-soft ${flush ? "p-4" : "mt-2"}`}>Photo: <a className="underline underline-offset-2" href={s.href} target="_blank" rel="noreferrer">{s.by}</a>, Unsplash</figcaption>
      </div>
    </figure>))}</>;
}

/** Which photograph may stand for which dish. A photo is used only when it shows that kind of food, and is always
 *  captioned as an illustration: the restaurants in the catalogue have no pictures of their own. */
import type { Dish } from "./types";

const files = import.meta.glob<string>("../assets/food/*.webp", { eager: true, import: "default", query: "?url" });
const url = (name: string) => files[`../assets/food/${name}.webp`];

interface Shot { shows: string; by: string; page: string; at?: string }
const S = "https://unsplash.com/photos/";
const SHOTS: Record<string, Shot> = {
  dosa: { shows: "masala dosa", by: "Paul", page: "dosa-with-masala-and-chutney-breakfast-5oF7d_hPJG4" },
  idli: { shows: "idli with sambar", by: "PRATEEK JAISWAL", page: "a-green-tray-topped-with-different-types-of-food-lY2m5lxJrmQ" },
  vada: { shows: "medu vada", by: "VB World Namma Veedu Vasanta Bhavan", page: "vada-served-with-assorted-chutneys-and-sambar-V9_D4fo23T0", at: "50% 70%" },
  biryani: { shows: "vegetable biryani", by: "Anil Sharma", page: "a-bowl-of-rice-and-a-bowl-of-yogurt-seJrQGuPJKw", at: "30% 70%" },
  "meat-biryani": { shows: "meat biryani", by: "HAIZAM MUHAMMED", page: "a-bowl-of-food-on-a-black-table-xL0uEoH7L9E", at: "70% 50%" },
  noodles: { shows: "stir-fried noodles", by: "Zoshua Colah", page: "stir-fried-noodles-with-green-onions-_2N4aKtju_w" },
  "fried-rice": { shows: "vegetable fried rice", by: "Zoshua Colah", page: "vegetable-fried-rice-dinner-plate-hl3fkpPLcQs" },
  paneer: { shows: "paneer butter masala", by: "Kalyani Akella", page: "a-table-topped-with-bowls-of-food-and-a-plate-of-nachos-gml9g1kRQcM", at: "0% 60%" },
  manchurian: { shows: "a chilli stir-fry", by: "Pixelsnap Visualz", page: "a-white-bowl-filled-with-stew-next-to-a-leafy-branch-jmp5ztWNPnU" },
  "pani-puri": { shows: "pani puri", by: "Sandip Karangiya", page: "a-metal-plate-filled-with-small-pastries-covered-in-orange-and-white-icing-bLPoclfuyVY", at: "62% 60%" },
  "vada-pav": { shows: "vada pav", by: "Tanmay Agrawal", page: "white-and-brown-bread-on-brown-wooden-table-nYoXNX5dEL0" },
  "pav-bhaji": { shows: "pav bhaji", by: "Shakti Rajpurohit", page: "brown-bread-on-white-ceramic-plate-73L6wSNLpSk", at: "20% 70%" },
  "gulab-jamun": { shows: "gulab jamun being fried", by: "jaikishan patel", page: "red-round-fruits-in-black-cooking-pan-uwu2ZLDmX8k" },
  prawn: { shows: "prawn curry", by: "Zayed Ahmed Zadu", page: "shrimp-curry-in-a-metal-bowl-surrounded-by-fresh-vegetables-JcJ5k21tiA0" },
  fish: { shows: "spiced fried fish", by: "Abhijit Biswas", page: "two-spiced-fish-with-lime-slices-and-cilantro-IzGKXGtuI1Q" },
  salad: { shows: "a green salad", by: "joe boshra", page: "fresh-salad-with-greens-cheese-and-vegetables--wzH0yS7jIw", at: "80% 60%" },
  "grilled-chicken": { shows: "a grilled chicken bowl", by: "AnaCristina Smith", page: "a-plate-of-chicken-black-beans-corn-and-salsa-cIXQYJ8V0Gw" },
  dal: { shows: "a dal", by: "Anil Sharma", page: "a-bowl-of-yellow-dal-with-garnishes-and-bread-O_MFjbig3hA" },
  brownie: { shows: "a chocolate brownie", by: "Shivansh Sethi", page: "chocolate-cake-with-white-icing-on-white-ceramic-plate-dKT6Q7q2UKs" },
  "butter-chicken": { shows: "butter chicken", by: "Raman", page: "brown-and-green-dish-on-brown-wooden-bowl-sqcH2q7lkvo" },
  curry: { shows: "a spicy red curry", by: "Vishnu Vk", page: "cooked-food-with-tomato-sauce-Y8D0t9baHJw" },
  paratha: { shows: "a stuffed paratha", by: "Ananthan Chithiraikani", page: "a-plate-of-food-with-a-fork-and-a-knife-de8i6v3qsIw", at: "55% 70%" },
  chole: { shows: "a curry with fried bread", by: "Zoshua Colah", page: "vegetable-curry-with-poori-breakfast-PEaeoEHpKlo" },
  thali: { shows: "a thali", by: "Zoshua Colah", page: "indian-thali-is-served-with-side-dishes-gep3f7NQzZY", at: "40% 60%" },
};

/** Catalogue dish name, without its size, to photo. Names that are missing get a plate instead of a near miss. */
const OF: Record<string, string> = {
  "Masala Dosa": "dosa", "Mysore Masala Dosa": "dosa", "Idli Sambar": "idli", "Medu Vada": "vada", "Chettinad Chicken": "curry",
  "Veg Dum Biryani": "biryani", "Paneer Biryani": "biryani", "Hyderabadi Chicken Biryani": "meat-biryani", "Mutton Biryani": "meat-biryani",
  "Veg Hakka Noodles": "noodles", "Schezwan Fried Rice": "fried-rice", "Veg Manchurian": "manchurian", "Chilli Paneer": "manchurian",
  "Paneer Butter Masala": "paneer", "Kadai Paneer": "paneer", "Dal Makhani": "dal", "Butter Chicken": "butter-chicken", "Rogan Josh": "curry",
  "Aloo Paratha": "paratha", "Chole Bhature": "chole", "Pani Puri": "pani-puri", "Vada Pav": "vada-pav", "Pav Bhaji": "pav-bhaji",
  "Gulab Jamun": "gulab-jamun", "Chocolate Brownie": "brownie", "Prawn Curry": "prawn", "Fish Fry": "fish",
  "Quinoa Salad": "salad", "Paneer Tikka Salad": "salad", "Grilled Chicken Bowl": "grilled-chicken",
};
export const baseName = (name: string) => name.replace(/ \((Combo|Large|Regular|Special)\)$/, "");
export interface Picture extends Omit<Shot, "page"> { large: string; small: string; href: string }
const picture = (k: string): Picture => { const { page, ...s } = SHOTS[k]; return { ...s, href: S + page, large: url(k), small: url(`${k}-s`) }; };
export const photoOf = (dish: Pick<Dish, "name">): Picture | null => { const k = OF[baseName(dish.name)]; return k ? picture(k) : null; };
/** The group screen's picture. It stands for no dish. */
export const TABLE = picture("thali");
/** The two large landing pictures, one per theme. */
export const HERO = {
  light: { shows: "idli with chutneys", by: "PRATEEK JAISWAL", href: `${S}a-white-plate-topped-with-food-next-to-bowls-of-sauce-1chXWWjATP8`, src: url("hero-plate") },
  dark: { shows: "idli with sambar", by: "PRATEEK JAISWAL", href: `${S}a-green-tray-topped-with-different-types-of-food-lY2m5lxJrmQ`, src: url("hero-idli") },
};

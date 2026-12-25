import { useQuery } from "@tanstack/react-query";
import { inr } from "../lib/api";
import { api } from "../lib/api";
import { useGenie } from "../lib/store";
import type { Order } from "../lib/types";
import { Notice } from "./bits";
import { DishPhoto } from "./DishPhoto";
import { OrderTimeline } from "./Generative";
import { Photo } from "./Photo";

export default function Orders() {
  const { order, ask } = useGenie();
  const q = useQuery({ queryKey: ["orders", order?.order_id, order?.status], queryFn: () => api<Order[]>("/orders") });
  const active = q.data?.filter((o) => !["DELIVERED", "CANCELLED"].includes(o.status)) ?? [], past = q.data?.filter((o) => !active.includes(o)) ?? [];
  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-8">
      <div className="flex justify-between items-center gap-4"><h1 className="text-3xl font-medium">Orders</h1>{!!q.data?.length && <button className="btn btn-ember" onClick={() => ask("Order my usual")}>Order my usual</button>}</div>
      {q.isPending && <div className="skeleton h-32 mt-6" />}{q.isError && <Notice>{(q.error as Error).message}</Notice>}
      {q.data?.length === 0 && <div className="py-8 grid md:grid-cols-[1fr_1.5fr] gap-8 md:gap-12 items-end">
        <div className="order-2 md:order-1"><p className="text-3xl font-display font-medium text-balance">Nothing ordered yet.</p><p className="text-soft mt-2">Your orders and their live progress will appear here.</p><button className="btn btn-ember mt-5" onClick={() => ask("Surprise me")}>Surprise me</button></div>
        <Photo className="order-1 md:order-2 h-56 sm:h-80 md:h-[26rem]" />
      </div>}
      <div className="mt-6 space-y-6">{active.map((o) => <OrderTimeline key={o.order_id} order={o} />)}</div>
      {past.length > 0 && <ul className="mt-6">{past.map((o) => <li key={o.order_id} className="border-t border-line py-4 flex gap-4">
        <DishPhoto dish={o.items[0]} className="size-16" /><div className="flex-1 min-w-0"><h2 className="font-medium">{o.restaurant_name}</h2><p className="text-sm text-soft">{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</p><p className="text-sm text-soft">{new Date(o.placed_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, {o.status === "CANCELLED" ? "cancelled" : "delivered"}</p></div>
        <p className="num text-lg font-semibold">{inr(o.total_inr)}</p></li>)}</ul>}
    </div>
  );
}

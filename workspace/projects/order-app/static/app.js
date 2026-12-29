"use strict";

// 只用固定的 SVG 图形绘制花材，订单字段一律作为纯文本插入。
function petals(count, shape) {
  return Array.from({ length: count }, (_, i) =>
    `<g transform="rotate(${i * 360 / count} 24 18)">${shape}</g>`
  ).join("");
}

const flowers = new Map([
  ["郁金香", ["#ffebe9", `
    <path fill="#d54950" d="M11 10Q14 10 17 14L23 4L30 12L36 8Q39 31 24 31T11 10"/>
    <path fill="#ff8278" d="M11 9Q26 13 30 29Q10 37 11 9"/>
    <path fill="#f56965" d="M36 8Q22 14 20 30Q38 35 36 8"/>`]],
  ["洋桔梗", ["#f2edff", `
    <path fill="#9e75cf" d="M24 8Q38 2 37 15Q45 22 32 26Q24 37 16 26Q5 28 10 15Q13 1 24 8"/>
    <path fill="#cbabf3" d="M13 13Q20 12 24 16Q27 8 35 14Q35 26 24 27Q16 26 13 13"/>
    <path fill="#8357aa" d="M18 15Q19 7 26 12Q34 10 28 20L24 22Z"/>
    <circle cx="24" cy="16" r="3" fill="#ebd4ff"/>`]],
  ["向日葵", ["#fff3d8", `
    ${petals(14, '<path d="M24 1Q16 11 24 15Q31 7 24 1" fill="#ef9709"/>')}
    ${petals(11, '<ellipse cx="24" cy="10" rx="3" ry="7" fill="#ffcc28"/>')}
    <circle cx="24" cy="18" r="8" fill="#814420"/>
    ${petals(8, '<circle cx="24" cy="13" r="1" fill="#ba7131"/>')}`]],
  ["玫瑰", ["#ffe6ee", `
    ${petals(6, '<circle cx="24" cy="11" r="8" fill="#de4767"/>')}
    ${petals(5, '<path d="M24 18Q8 4 25 6Q33 7 24 18" fill="#ff8299"/>')}
    <circle cx="24" cy="18" r="7" fill="#bb244c"/>
    <path d="M18 18Q26 10 28 20Q25 16 21 21" fill="#ff94af"/>`]],
  ["绣球", ["#e4f0ff", `
    <circle cx="24" cy="18" r="14" fill="#5082c4"/>
    ${petals(7, '<path fill="#89b0f5" d="M24 6C18-1 14 7 21 9C17 15 23 17 25 11C31 15 32 7 27 7Q30 1 24 6"/><circle cx="24" cy="9" r="1.4" fill="#fff"/>')}
    ${petals(4, '<circle cx="24" cy="14" r="4" fill="#bddeff"/>')}
    <circle cx="24" cy="18" r="2" fill="#fff"/>`]],
  ["雏菊", ["#dfefdc", `
    ${petals(11, '<ellipse cx="24" cy="10" rx="3.2" ry="8" fill="white"/>')}
    <circle cx="24" cy="18" r="6" fill="#f5b220"/>`]],
]);

function flowerIcon(name) {
  const [background, bloom] = flowers.get(name) || flowers.get("雏菊");
  return `<svg viewBox="0 0 48 48" width="44" height="44" aria-hidden="true">
    <rect width="48" height="48" rx="13" fill="${background}"/>
    <path d="M24 25V44" stroke="#48815a" stroke-width="2.5"/>
    <path d="M24 43Q10 42 9 29Q22 31 24 43" fill="#76a960"/>
    <path d="M24 41Q27 29 40 28Q38 40 24 41" fill="#48815a"/>
    ${bloom}
  </svg>`;
}

const list = document.querySelector("#orders");
const row = document.querySelector("#row");
const dialog = document.querySelector("dialog");
const keyword = document.querySelector("#keyword");
const filters = document.querySelectorAll("#filters button");
const count = document.querySelector("#count");
const feedback = document.querySelector("#feedback");
const message = document.querySelector("#message");
const reset = document.querySelector("#reset");
const retry = document.querySelector("#retry");
let orders = [];
let selectedStatus = "";

function fillOrder(container, order) {
  const product = container.querySelector(".product");
  product.innerHTML = flowerIcon(order.product);
  const quantity = document.createElement("span");
  quantity.textContent = `× ${order.quantity}`;
  product.append(order.product, quantity);
  const badge = container.querySelector(".badge");
  badge.dataset.status = order.status;
  badge.textContent = order.status;
  container.querySelector(".id").textContent = order.id;
  container.querySelector(".customer").textContent = order.customer;
  container.querySelector(".time").textContent = order.time;
  container.querySelector(".amount").textContent = `¥${(order.total_cents / 100).toFixed(2)}`;
}

function render() {
  const query = keyword.value.trim().toLowerCase();
  const matches = orders.filter(order =>
    (!selectedStatus || order.status === selectedStatus) &&
    [order.id, order.customer, order.product].some(value => value.toLowerCase().includes(query))
  );
  count.textContent = `共 ${matches.length} 笔`;
  for (const button of filters) {
    button.setAttribute("aria-pressed", button.dataset.status === selectedStatus);
  }

  list.replaceChildren();
  for (const order of matches) {
    const entry = row.content.cloneNode(true);
    fillOrder(entry, order);
    const details = entry.querySelector(".details");
    details.setAttribute("aria-label", `查看 ${order.id} 详情`);
    details.addEventListener("click", () => {
      fillOrder(dialog, order);
      dialog.querySelector(".note").textContent = order.note || "无";
      dialog.showModal();
    });
    list.append(entry);
  }
  feedback.hidden = matches.length > 0;
  reset.hidden = orders.length === 0;
  message.textContent = orders.length ? "没有符合条件的订单" : "暂无订单";
}

keyword.addEventListener("input", render);
for (const button of filters) {
  button.addEventListener("click", () => {
    selectedStatus = button.dataset.status;
    render();
  });
}
reset.addEventListener("click", () => {
  keyword.value = "";
  selectedStatus = "";
  render();
  keyword.focus();
});

async function loadOrders() {
  retry.hidden = true;
  message.textContent = "正在加载订单…";
  try {
    const response = await fetch("/api/orders");
    if (!response.ok) throw new Error(response.status);
    const data = await response.json();
    if (!Array.isArray(data.orders)) throw new Error("订单格式错误");
    orders = data.orders;
  } catch {
    message.textContent = "订单加载失败，请检查网络后重试。";
    retry.hidden = false;
    return;
  }
  for (const control of [keyword, ...filters]) control.disabled = false;
  render();
}

retry.addEventListener("click", loadOrders);
loadOrders();

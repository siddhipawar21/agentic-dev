from pathlib import Path

p = Path("generated_projects/8128e043-8116-43b7-adfd-dc96efc45b06/static/index.html")
t = p.read_text(encoding="utf-8").replace("\r\n", "\n")

target = """                  <span class="px-2 py-0.5 rounded text-[10px] font-medium ${idx % 3 === 0 ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30' : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'}">
                    ${idx % 3 === 0 ? 'Expiring Soon' : 'Fresh'}
                  </span>"""

replacement = """                  <div class="flex items-center gap-2">
                    <span class="px-2 py-0.5 rounded text-[10px] font-medium ${idx % 3 === 0 ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30' : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'}">
                      ${idx % 3 === 0 ? 'Expiring Soon' : 'Fresh'}
                    </span>
                    <button data-action="edit" onclick="editItem('${item.id}', '${item.name || item.title}', ${qty})" class="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-cyan-400 hover:bg-slate-700">Edit</button>
                  </div>"""

helper = """
    window.editItem = function(id, name, qty) {
      const nameInp = document.getElementById('item-name');
      const qtyInp = document.getElementById('item-qty');
      if (nameInp) nameInp.value = name;
      if (qtyInp) qtyInp.value = Number(qty) + 1;
    };
"""

assert target in t, "Target not found in static/index.html"
t = t.replace(target, replacement)
t = t.replace("async function addPantryItem() {", helper + "\n    async function addPantryItem() {")
p.write_text(t, encoding="utf-8")
print("Updated static/index.html successfully")

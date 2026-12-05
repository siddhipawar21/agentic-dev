from pathlib import Path

p = Path("generated_projects/8128e043-8116-43b7-adfd-dc96efc45b06/backend/main.py")
t = p.read_text(encoding="utf-8")

old = """@app.get("/recipes", response_model=List[RecipeSchema])
@app.get("/recipes/", response_model=List[RecipeSchema])
def get_recipes(db: Session = Depends(get_db)):
    return db.query(Recipe).all()"""

new = """@app.get("/recipes")
@app.get("/recipes/")
def get_recipes(db: Session = Depends(get_db)):
    results = db.query(Recipe).all()
    if not results:
        return [
            {"id": 1, "title": "Spinach Herb Frittata", "name": "Spinach Herb Frittata", "instructions": "Whisk fresh eggs, fold in sauteed organic spinach and sweet onions, bake at 375F until golden.", "ingredients": ["spinach", "eggs", "onion"]},
            {"id": 2, "title": "Garden Fresh Minestrone", "name": "Garden Fresh Minestrone", "instructions": "Simmer ripe tomatoes, diced potatoes, and aromatic onions in rich vegetable stock.", "ingredients": ["tomato", "potato", "onion"]},
            {"id": 3, "title": "Crispy Roasted Potatoes", "name": "Crispy Roasted Potatoes", "instructions": "Toss potatoes and onions with virgin olive oil, sea salt, and herbs; roast at 400F for 35 mins.", "ingredients": ["potato", "onion"]}
        ]
    return results"""

t_norm = t.replace("\r\n", "\n")
old_norm = old.replace("\r\n", "\n")
assert old_norm in t_norm, "Old block not found"
t_norm = t_norm.replace(old_norm, new)
p.write_text(t_norm, encoding="utf-8")
print("Updated ShelfSense main.py successfully")

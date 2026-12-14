# A reusable illustrated recipe index

Use for an authored cooking page that already has working recipe links,
cards and `data-recipe-made` controls. The local proof is
`~/ArtCraft/The Cabin/For Julia/The-Cookie-Box.html`. Its checks last for
the preview only. Keep the magazine's original controls in production.

1. Follow `docs/EDITION-COMPONENTS.md` in the magazine checkout. Reference
   the shared edition stylesheet and module once. Use current approved names,
   IDs and dimensions. The Mini gallery lives at `/design-system/`.
2. Add `data-illustrated` to the existing `.try-soon` list. Keep the normal
   links. Add a sibling template inside `[data-cooking-page]`. The inert
   template pairs each drawing with the recipe ID. It survives list redraws.
3. Keep the existing cooking, capture, state and checklist scripts in place.
   The module watches direct list replacements, matches current targets
   and reads existing checkboxes. The filter changes the view only.

```html
<link rel="stylesheet" href="../assets/edition.css">
<ul class="try-soon" data-illustrated>
  <li><a href="#russian-tea-cakes">Russian Tea Cakes</a></li>
</ul>
<template data-recipe-art>
  <img data-for="russian-tea-cakes" src="russian-tea-cakes.png"
       width="120" height="106" alt="">
</template>
<script type="module" src="../assets/edition.js"></script>
```

Test with a missing file and with JavaScript off. The names still lead to
the original recipes. With the catalog loaded, check a recipe, follow the
shopping list, filter the index and reload. On a swappable page verify a
replacement without mapped art gets a plain link and never the prior drawing.
Check keyboard focus and the all-made case. Fixed cookie pages retain their
existing restrictions on Save and Swap.

This is an index illustration, separate from a reviewed instructional
figure. Put authoritative step art through the [illustration workflow](illustrations.md).
Keep issue-specific artwork and recipe data separate from the shared module.

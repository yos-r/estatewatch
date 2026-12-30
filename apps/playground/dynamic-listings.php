<!doctype html>
<html lang="fr">
<meta charset="utf-8">
<title>Fictional property listings</title>
<h1>Annonces fictives</h1>
<main id="listings"></main>
<p id="loading" role="status">Chargement</p>
<p id="ready" hidden>Résultats disponibles</p>
<button id="load-more" disabled>Afficher plus</button>
<button id="replace" disabled>Remplacer la première annonce</button>
<script>
  const listings = document.querySelector('#listings');
  const loading = document.querySelector('#loading');
  const more = document.querySelector('#load-more');
  const replace = document.querySelector('#replace');
  const initial = <?= json_encode(strstr(file_get_contents(__DIR__ . '/static-listings.html'), '<article'), JSON_HEX_TAG | JSON_THROW_ON_ERROR) ?>;
  // Deliberately leave the container empty until the initial timer fires.
  setTimeout(() => {
    listings.innerHTML = initial.replace('</main>', '');
    loading.hidden = true;
    document.querySelector('#ready').hidden = false;
    more.disabled = false;
    replace.disabled = false;
  }, 1000);

  let batch = 0;
  more.addEventListener('click', () => {
    more.disabled = true;
    loading.hidden = false;
    setTimeout(() => {
      const id = batch === 0 ? 'demo-103' : 'demo-101';
      const title = batch === 0 ? 'Maison au Bardo' : 'Appartement à El Menzah';
      const price = batch === 0 ? '440 000 DT' : '385 500 DT';
      listings.insertAdjacentHTML('beforeend',
        `<article data-id="${id}"><h2>${title}</h2><p class="price">${price}</p></article>`);
      batch += 1;
      listings.dataset.batch = String(batch);
      loading.hidden = true;
      more.disabled = batch >= 2;
    }, 350);
  });

  replace.addEventListener('click', () => {
    const first = listings.querySelector('article');
    first.replaceWith(first.cloneNode(true));
  });
</script>

<!doctype html>
<html lang="fr">
<meta charset="utf-8">
<title>Ventes fictives à Grand Tunis</title>
<h1>Exercice WebDriver</h1>
<section id="property-results" aria-busy="true"></section>
<button type="button" disabled>Autres annonces</button>
<script>
  const batches = [
    [['ex-01', 'Appartement aux Jardins de Carthage', '490 000 DT'],
     ['ex-02', 'Maison au Bardo', '520 000 DT']],
    [['ex-02', 'Maison au Bardo', '520 000 DT'],
     ['ex-03', 'Terrain à La Soukra', '190 000 DT'],
     ['ex-04', 'Villa à La Marsa', '875 500 DT']],
    [['ex-04', 'Villa à La Marsa', '875 500 DT']],
    [['ex-05', 'Appartement à Ariana', '295 000 DT']],
  ];
  const results = document.querySelector('#property-results');
  const more = document.querySelector('button');
  let batch = 0;

  function showBatch() {
    more.disabled = true;
    results.setAttribute('aria-busy', 'true');
    setTimeout(() => {
      for (const [id, title, price] of batches[batch]) {
        const card = document.createElement('article');
        card.dataset.reference = id;
        const heading = document.createElement('h2');
        heading.textContent = title;
        const asking = document.createElement('p');
        asking.className = 'asking-price';
        asking.textContent = price;
        card.append(heading, asking);
        results.append(card);
      }
      batch += 1;
      results.setAttribute('aria-busy', 'false');
      more.disabled = batch >= batches.length;
    }, 450);
  }
  more.addEventListener('click', showBatch);
  showBatch();
</script>

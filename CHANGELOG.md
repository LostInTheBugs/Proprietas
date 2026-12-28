## 2026.12.038 — 2026-12-28

- Nullabilité des colonnes lues par l'API (audit 157, constat 2) : une colonne NULLABLE restée NULL en base (migration antérieure, import d'une ancienne sauvegarde, SQL direct) ne fait plus répondre 500 sur les routes de lecture. Les schémas de sortie tolèrent tous leurs champs texte, booléens et numériques (valeur neutre : chaîne vide, faux, 0) — un champ `Optional` garde son `null` ; `ContratOut.date_fin` (durée indéterminée) et `MouvementOut.piece_path` (aucun justificatif) deviennent facultatifs et renvoient `null` au lieu d'une chaîne vide. Les 22 colonnes qui ne doivent jamais être vides — montants et quantités (parts d'appel, budget, mouvement, travaux, contrat, carnet d'entretien, tantiemes), booléens d'état (clôture d'exercice, convocation envoyée, appel incluant le fonds de travaux, fonds de travaux actif, relance automatique, renouvellement automatique), réglages numériques (port SMTP, jour et seuil de relance, taux du fonds de travaux, délai de rappel), rôle d'un compte, voix d'un vote et date du journal d'audit — sont remplies avec leur valeur par défaut, reçoivent un `server_default` et deviennent NOT NULL (migration automatique, 14 tables). Un GET de liste et de détail par modèle, toutes ces colonnes nullables mises à NULL en base, répond 200.
- Audit 036, lot G (hygiène) : plus aucun échec de chargement silencieux dans l'interface — les 68 `.catch` vides qui laissaient un écran vide ou périmé sans rien dire (un GET /api/copro en 500 donnait une page Réglages blanche) affichent désormais un bandeau « Impossible de charger … » ; quatre sites restent muets parce que l'échec y est sans effet (étiquette de version du pied de page, déconnexion suivie d'une navigation, préférence de thème), raison écrite dans le code. L'audit « coordonnées bancaires » porte aussi le titulaire et la banque des deux comptes, et une première saisie (aucune valeur auparavant sur l'IBAN, le BIC, le titulaire ou la banque) n'allume plus l'avertissement « changement récent » des documents pendant 30 jours — un texte déjà enregistré n'est pas modifié. Le bundle est découpé par route : chunk principal 195 ko (gzip 64 ko) au lieu d'un seul fichier de 1 193 ko, l'éditeur de texte riche (469 ko) n'est plus chargé qu'à l'ouverture d'une résolution. Nouveau contrôle de cohérence comptable en lecture seule (`GET /api/controle-coherence`, réservé au syndic : somme des mouvements par exercice et clôture, lettrages orphelins, mouvements hors exercice, fonds de travaux négatif) avec sa carte dans Réglages → Serveur ; au démarrage après un changement de version, ce contrôle et un GET interne de /api/copro sont lancés et leur résultat s'affiche dans la carte Mises à jour. Un job CI rejoue l'upgrade depuis la dernière version taguée sur SQLite et PostgreSQL.

## 2026.12.037 — 2026-12-27

- Exercice clôturé ou approuvé verrouillé partout : toute écriture touchant un exercice clôturé ou dont les comptes sont approuvés par l'AG est refusée en 422 (« L'exercice AAAA est clôturé » ou « … ses comptes sont approuvés ») — création, modification, suppression et reclassement d'un mouvement (dépense, encaissement, paiement copropriétaire, transfert vers le fonds de travaux, avoir, lettrage, facture à payer), création, modification et suppression d'un appel, génération et régénération des appels, appel d'arriérés ; la régularisation des charges garde sa propre règle (comptes approuvés). Une opération dont la date n'est pas dans l'année de son exercice est refusée (422), sauf un appel de provisions émis en N−1 pour l'exercice N (émission au 1er du mois précédent, tâche 151) ; un mouvement modifié ou reclassé contrôle l'exercice source et l'exercice cible. Le transfert vers le fonds de travaux ne se rabat plus sur le dernier exercice quand celui de l'année n'existe pas : 422 « Créez l'exercice AAAA », avec un lien vers la création de l'exercice dans les réglages.
- Anti-double enregistrement : les boutons qui créent de l'argent ou envoient des messages (transfert vers le compte du fonds de travaux, paiement d'un copropriétaire, mouvement, appel de fonds, régénération des appels, imputation d'un avoir, appel d'arriérés, envoi des échéanciers, rappels, messages) sont désactivés pendant la requête, avec l'indicateur « Enregistrement… », et un double clic ne déclenche qu'une seule requête. Côté serveur, l'en-tête `Idempotency-Key` (UUID par ouverture de modale) rend idempotents le transfert, le paiement, la création d'un mouvement et l'envoi des échéanciers : la clé et la réponse sont gardées par copropriété pendant 24 h (table `cles_idempotence`), et la même clé revenue renvoie la même réponse sans créer de doublon. L'envoi des échéanciers saute en plus les destinataires déjà servis le même jour pour le même exercice, sauf si l'utilisateur coche « Renvoyer quand même » ; l'écran indique alors combien de destinataires ont été sautés. L'avoir (409 si déjà imputé), les arriérés et les rappels gardent leur protection existante. La confirmation du transfert vers le fonds de travaux affiche les soldes du compte du syndicat et du compte du fonds de travaux avant et après.
- Réglages robustes (audit 157, points 3, 4 et 6, plus point 5) : `PUT /api/copro` avec un champ texte à null (`ville: null` et tout autre champ texte libre) enregistre désormais une chaîne vide au lieu d'un NULL qui faisait répondre 500 au GET suivant ; un champ obligatoire envoyé à null (`nom`) répond 422 clair. La validation se fait AVANT le commit : un PUT refusé (422) n'enregistre rien, alors qu'une erreur de sérialisation arrivait auparavant après le commit. À la lecture, `CoproOut` tolère NULL sur tous ses champs texte par un validateur générique (plus de liste à tenir à jour) et un texte déjà stocké n'est pas modifié. L'IBAN et le BIC ne sont validés que s'ils sont MODIFIÉS (valeur normalisée différente de celle en base) : un ancien IBAN non conforme resté en base ne bloque plus l'enregistrement de la ville ni des autres champs, et inchangé il n'est ni réécrit ni audité (un IBAN ou BIC modifié reste refusé 422 s'il est non conforme). Côté écran, le formulaire Réglages n'envoie que les champs modifiés du bloc enregistré. La page Réglages ne dépend plus de `/api/copro` pour s'afficher : les onglets sont toujours rendus, chaque onglet qui charge ses propres données (copropriété, comptes utilisateurs, trésorerie, droits d'administration) affiche sa propre erreur avec un bouton « Réessayer », et l'onglet Serveur (Mises à jour) est toujours accessible au syndic comme à l'administrateur de l'instance, même quand `/api/copro` répond 500 (les cartes réservées à l'administrateur de l'instance restent les seules à appeler ses routes). Enfin, l'enregistrement d'un bloc n'écrase plus les saisies en cours des autres blocs : la réponse ne remplace que les champs de ce bloc (ville tapée puis « Enregistrer » des appels de fonds n'est plus perdue).

## 2026.12.036 — 2026-12-26

- Réglages : la page ne s'affiche plus vide. La migration des comptes bancaires de la tâche 153 a ajouté dix colonnes sans valeur par défaut ; restées NULL sur les copropriétés existantes, neuf champs texte faisaient échouer la validation de la réponse de `GET /api/copro` (erreur 500), et l'écran des réglages, qui attend la copropriété, ne rendait rien. La lecture de ces champs vides ne plante plus (chaîne vide renvoyée) et une erreur de chargement s'affiche à la place d'une page blanche ; un IBAN existant non conforme est signalé « IBAN existant non conforme, à corriger » dans la carte Comptes bancaires ; chaque carte est entourée d'un garde-fou React qui affiche un message si son rendu échoue au lieu de blanchir toute la page. L'écriture reste stricte : un IBAN (clé modulo 97) ou un BIC non conforme envoyé à l'enregistrement est toujours refusé en 422 ; un texte déjà stocké n'est pas modifié.

## 2026.12.035 — 2026-12-25

- Documents : le dossier « Devis et factures » est scindé en deux dossiers, « Devis » et « Factures ». À la création, un devis va dans « Devis », une facture dans « Factures » — y compris une facture rattachée à un contrat — et seuls les contrats, avenants et attestations d'assurance restent dans « Contrats ». Migration automatique : seuls les documents restés à la racine de leur dossier par défaut sont reclassés (devis vers « Devis », factures vers « Factures », factures encore rangées dans « Contrats » vers « Factures ») ; un document déplacé à la main dans un autre dossier ou dans un sous-dossier ne bouge pas, les sous-dossiers créés dans « Devis et factures » (renommé « Factures ») sont conservés.

## 2026.12.034 — 2026-12-25

- Suivi des sommes dues → « Appeler les arriérés » : la saisie de la date d'émission au clavier ne ferme plus la modale. L'aperçu n'est demandé que pour une date complète et plausible (année 2000 à 2100), 400 ms après la dernière frappe ; une erreur d'aperçu s'affiche dans la modale sous le champ et désactive « Créer les appels » sans jamais fermer la modale. Côté serveur, une date partielle ou dont l'année sort de 2000 à 2100 répond 422 « Date d'émission invalide » avant toute recherche d'exercice. La date proposée par défaut est le 1er janvier de l'année de l'échéance du plan (le jour même si c'est postérieur), avec un avertissement non bloquant quand l'exercice de la date choisie n'est pas celui de l'échéance. Le test adversarial de `test_texte_riche.py` ne borne plus le temps réel : il vérifie par un compteur déterministe que le refus arrive avant de construire la grille 50 × 12, en gardant le plafond mémoire `tracemalloc`.
- Comptes bancaires de la copropriété (Réglages → carte « Comptes bancaires », syndic) : le compte du syndicat (titulaire, banque, IBAN, BIC) et un deuxième compte, séparé et rémunéré, pour le fonds de travaux (titulaire, banque, IBAN, BIC, type : compte courant séparé, Livret A, autre livret d'épargne, compte à terme, autre — loi 65-557, art. 14-2-1). Nouveau réglage « Où les copropriétaires versent-ils le fonds de travaux ? » : (a) directement sur le compte du fonds de travaux ou (b) sur le compte du syndicat, le syndic transférant ensuite — par défaut (b) pour un livret (un livret A n'accepte en général pas les virements de tiers), (a) sinon. IBAN (clé mod 97) et BIC validés côté serveur (422 clair) ; les IBAN et BIC sont visibles des copropriétaires mais leur modification reste au syndic et est auditée (ancienne et nouvelle valeur), avec un rappel « Les coordonnées bancaires ont changé le JJ/MM » dans les e-mails et PDF pendant 30 jours. Les documents envoyés aux copropriétaires (échéancier PDF et e-mail, relances, rappels de plan de règlement) indiquent les deux montants et les deux comptes si le choix est (a), ou un seul compte avec la mention « dont X € de fonds de travaux, reversés par le syndic sur le compte dédié (Livret A) » si le choix est (b) ; les arriérés vont sur le compte du syndicat (aucune part fonds de travaux identifiable). Trésorerie : mouvement « Transfert vers le compte du fonds de travaux » (Réglages, syndic) qui débite le compte du syndicat et crédite celui du fonds de travaux sans toucher aux comptes des copropriétaires ni à la régularisation. Migration Alembic (colonnes `coproprietes.*`, IBAN existant conservé comme compte du syndicat), vérifiée sous SQLite et PostgreSQL 16.

## 2026.12.033 — 2026-12-25

- Appels de provisions : dates d'émission et d'échéance réglables par copropriété (Réglages → carte « Appels de fonds », syndic) — « Jour d'échéance » (1 à 28, défaut 5), « Émission : le 1er du mois, N mois avant la période » (0 à 3, défaut 1 : l'appel de janvier N est émis le 01/12/N−1, rattaché à l'exercice N ; N = 0 : le 1er du mois de la période) et « Nombre d'appels par an par défaut » (1, 2, 4 ou 12, défaut 4) qui pré-remplit la régénération et sert de valeur par défaut à la génération. L'échéance tombe le jour réglé du premier mois de la période et l'émission le 1er du mois, N mois avant ce début ; le libellé porte la période (« Provisions 2027 — janvier (1/12) », « Provisions 2027 — T1 (1/4) »). L'aperçu de régénération, la régénération et la génération appliquent le même calcul ; l'échéancier PDF et l'e-mail affichent l'émission et l'échéance ; le statut « En retard » reste fondé sur l'échéance. Les appels déjà générés ne sont pas modifiés (pas de migration de données) : régénérer l'exercice pour appliquer les nouvelles dates.

## 2026.12.032 — 2026-12-25

- Échéancier des appels de fonds par copropriétaire (lot principal et ses annexes) : pour un exercice, la liste datée des appels — provisions (charges et fonds de travaux), arriérés constatés en AG (échéance du plan), travaux — avec pour chacun le montant appelé, déjà réglé (paiements imputés et avoirs, même calcul que le recouvrement, lettrage compris), le reste et son statut (payé, partiel, à venir, en retard), les avoirs et les totaux de l'année. PDF « Échéancier » par ensemble (en-tête de la copropriété, nom et adresse du copropriétaire, lots, tableau mois par mois, ligne d'arriérés mise en évidence avec son échéance, avoirs, totaux, IBAN du syndicat, rappel « Vous pouvez régler par avance plusieurs mois ; le minimum est l'appel du mois. ») et PDF groupé d'une page par ensemble pour la voie postale. Page Comptes : bouton « Envoyer les échéanciers » (syndic) — choix des destinataires, aperçu de l'e-mail et du PDF, puis un e-mail personnalisé (montant du mois, reste à payer, arriérés) avec SON PDF en pièce jointe ; les copropriétaires en voie postale sont signalés et figurent dans le PDF groupé ; les envois sont journalisés (date, destinataire, exercice) et l'historique s'affiche. Bouton « Mon échéancier (PDF) » pour le copropriétaire connecté, limité à ses ensembles. Réglage « Transparence des comptes » (Réglages, syndic) : « Privé » par défaut, y compris pour les copropriétés existantes — chacun ne voit que ses comptes, comme en 2026.12.031 ; « Partagé » ajoute un tableau « Situation de tous les copropriétaires » (nom, lots, appelé, réglé, reste, arriérés, statut ; montants seulement, jamais d'e-mail, de téléphone ni d'adresse d'autrui), servi par une route dédiée `/api/situation-generale` qui répond 403 à un non-syndic en mode Privé, et que le syndic peut joindre à l'e-mail d'échéancier ; les routes filtrées des tâches 147 et 148 restent filtrées dans les deux modes. Le changement de réglage est audité (qui, quand, ancienne et nouvelle valeur) ; l'écran rappelle les conséquences RGPD (base légale, information des personnes) et qu'une décision d'AG est recommandée avant d'activer le partage. Migration Alembic (colonne `coproprietes.transparence_comptes`, table `echeanciers_envoyes`), vérifiée sous SQLite et PostgreSQL 16. Régénération des appels sans ligne de budget : le message devient « Aucune ligne de budget pour 2027 : ajoutez le budget avec "+ Ligne budget". Un appel de fonds saisi à la main ne compte pas comme budget. » ; un appel saisi à la main dont le libellé contient « budget » porte un avertissement non bloquant. Tests fragiles stabilisés : les dates de `test_ag_sondage_dates.py` suivent le jour d'exécution, et le tableau adversarial de `test_texte_riche.py` garde une borne de temps élargie à 5 s avec un plafond mémoire déterministe (tracemalloc, 20 Mo). Statut « En retard » limité aux appels dont l'échéance est passée et qui gardent un reste dû : un appel à échéance future est « À venir », et sans retard le tableau partagé affiche « À jour » ; PDF de l'échéancier : colonne « Échéance » élargie à 22 mm pour qu'aucune date ne se coupe ; tableau « Situation de tous les copropriétaires » : colonnes espacées et colonne Statut en badge.

## 2026.12.031 — 2026-12-25

- Test de création d'AG annuelle en sondage : l'attendu du modèle de résolutions types se calcule sur la date de l'AG (premier jour proposé au sondage) et non sur le jour d'exécution du test ; il n'échoue plus entre le 25 et le 31 décembre, quand les plages J+7 à J+9 tombent sur l'année suivante.
- Confidentialité des comptes par lot : un copropriétaire ne reçoit plus les comptes d'un autre lot. Côté serveur, les routes `/api/lots`, `/api/lots/soldes`, `/api/exercices/{id}/appels` (seules ses parts ; le total collectif de l'appel et le montant du fonds de travaux sont masqués pour lui), `/api/exercices/{id}/mouvements` (ses encaissements et les dépenses collectives), `/api/export/quittances/{id}` (seulement ses quittances ; le lot d'un autre répond 404) et `/api/consolide` (encaissé, impayés, solde et fonds de travaux masqués) sont filtrées sur ses lots. Les relances (`/api/relances` et `/api/relances/historique`), l'export du registre des copropriétés, le grand livre CSV et les PDF du compte de gestion et du rapport annuel (détail par lot et impayés nominatifs) sont réservés au syndic ; les boutons correspondants sont masqués aux copropriétaires, et l'écran des appels affiche « Ma part » à la place du total. Les annexes comptables, agrégées, restent accessibles.

## 2026.12.030 — 2026-12-24

- Tableau de bord : la carte « Situation par lot » d'un copropriétaire s'appelle désormais « Ma situation » et ne montre que ses lots et ses ensembles (lot principal et ses annexes). Les totaux des paiements de tous les lots — encaissé de l'exercice et cotisations au fonds de travaux — lui sont masqués (valeur vide) : avec peu de copropriétaires, ils permettraient de déduire ce que les autres ont payé. Les agrégats collectifs de la copropriété (budget voté, dépenses, trésorerie, exercices à régulariser, nombre de lots) restent visibles. Le syndic garde la vue complète, sans changement.
- Arriérés constatés en AG appelés depuis le plan de règlement : bouton « Appeler les arriérés » avec aperçu (date d'émission, exercice destinataire, lignes à appeler) qui crée un seul appel par copropriétaire débiteur, dans l'exercice de la date d'émission, à l'échéance du plan, sans cotisation au fonds de travaux et hors provisions de la régularisation des charges (nouvelle nature d'appel « arrieres », badge « Arriérés » sur la carte des appels) ; une ligne déjà appelée n'est jamais appelée deux fois, un crédit ne crée aucun appel, et supprimer l'appel rend la ligne « non encore appelée ». Le « non appelé » estimé (régularisation, comptes par année, récapitulatif) déduit les arriérés appelés par ensemble, exercices les plus anciens d'abord : l'estimé total ne change pas, seul le partage entre appelé et non appelé évolue. Une fois les arriérés appelés, l'avancement de la ligne se lit sur les paiements imputés à son appel par le recouvrement (FIFO : les provisions courantes sont soldées avant l'arriéré) ; avant l'appel, le comportement reste estimé sur tous les encaissements et l'écran le signale (« non encore appelé : versements estimés »). Page Suivi des sommes dues : colonne « Appel » (lien vers l'appel ou statut). L'appel d'arriérés n'est ni modifiable ni recréé par la régénération des appels de provisions ; sa suppression le retire de l'exercice. Lettrage des paiements : la modale « + Paiement copropriétaire » et la fiche d'un mouvement proposent un choix facultatif « Affecter à » (automatique ou un appel précis du lot ou de son ensemble) ; le recouvrement impute d'abord chaque paiement lettré sur son appel, plafonné à son reste dû, puis le surplus et les paiements non lettrés suivent le FIFO habituel (arriérés en dernier). L'avancement d'une ligne de plan appelée reflète ce lettrage, un paiement existant peut être délettré ou re-lettré (journal d'audit), et un lettrage vers un appel d'une autre copropriété ou d'un lot hors de l'ensemble est refusé en 422. Badge « lettré » dans les mouvements et le décompte de recouvrement. Crédit constaté en AG (ligne de plan négative) : bouton « Imputer sur les provisions » qui enregistre des avoirs internes « Avoir — crédit constaté en AG » hors banque, lettrés sur les appels de provisions non payés de l'exercice choisi dans l'ordre d'échéance jusqu'à épuisement du crédit ; la trésorerie bancaire, les appels et la régularisation restent inchangés, les comptes par année comptent le crédit une seule fois, et la ligne passe à « Crédit imputé ».
- Page Comptes, carte « Appels de fonds » : les parts d'un appel sont regroupées par ensemble de lots (lot principal et ses annexes — cave, garage…) comme le recouvrement et les sommes dues. Une seule tuile par ensemble, « Lot 10 (+ 3, 5) — Nom du copropriétaire », portant le total charges + fonds de travaux de l'ensemble (un lot sans annexe reste seul) ; les sommes des tuiles égalent la somme des parts au centime près et le total de l'appel ne change pas. Dans la modification d'un appel, la saisie manuelle des parts reste lot par lot (la part est stockée par lot) mais les lignes sont regroupées sous leur ensemble avec un sous-total. L'API des appels expose le rattachement de chaque part (`lot_principal_id`, `lot_principal_numero`) et le nom du propriétaire de l'ensemble, limités à la copropriété du lot. Au passage, `paye` d'un appel redevient un booléen : deux encaissements imputés sur un même appel faisaient échouer la liste des appels de l'exercice (erreur 500) — l'appel est donc de nouveau marqué payé et son bouton « Modifier » désactivé, comme prévu.

## 2026.12.029 — 2026-12-24

- Appels de fonds : boutons « Modifier » et « Suppr. » sur chaque appel (syndic seul). La suppression est refusée en 422 avec un message en français si un mouvement y est rattaché, si un encaissement y est imputé (appel payé), s'il s'agit d'un appel de reprise ou de régularisation, ou si l'exercice est clôturé ou ses comptes approuvés. La modification (libellé, dates d'émission et d'échéance, montant total) est refusée dès qu'un encaissement est imputé ou que l'exercice est clôturé ou approuvé ; le nouveau montant est réparti selon la règle de la création (clés du budget pour les provisions, part du fonds de travaux proportionnelle au centime près), avec ajustement manuel par lot à condition que la somme des parts reste égale au total (refus 422 sinon). Bouton « Regénérer les appels de l'exercice » : aperçu des nouveaux montants, confirmation, puis suppression et recréation des appels de provisions depuis le budget voté — disponible seulement si aucun appel de l'exercice n'a de paiement. Journal d'audit : `appel_supprime`, `appel_modifie` (avant et après), `appels_provisions_regeneres`. Reprend la PR #150 (lBlBlT) pour le bouton Suppr. et le refus clair des mouvements rattachés.

## 2026.12.028 — 2026-12-24

- Suivi des sommes dues décidées en AG (« plans de règlement ») : le syndic saisit un plan (libellé, résolution d'AG facultative, date du constat, échéance) avec une ligne par ensemble de lots (lot principal + annexes) — montant positif dû au syndicat, négatif en crédit du copropriétaire — depuis la page « Suivi des sommes dues » ou depuis une résolution ; l'avancement se calcule à la lecture (encaissements des lots datés après le constat, imputés d'abord sur le plan le plus ancien) et chaque copropriétaire ne voit que sa propre ligne (tuile « Sommes dues » du tableau de bord, qui remplace « Impayés » — l'ancienne liste reste au syndic sur la page Recouvrement). Rappels e-mail automatiques par le planificateur existant (périodicité 1, 2, 3 ou 6 mois, J-30 et lendemain de l'échéance, jamais pour un crédit, arrêt dès que le reste est soldé ou le plan clos, un seul envoi par ligne et par jour), envoi manuel avec aperçu, historique des rappels, courriers PDF individuels ou groupés (adresse postale si connue, voie postale signalée, jamais d'envoi postal automatique). Les trois tables entrent dans la sauvegarde ; une ancienne sauvegarde sans elles se restaure normalement.
- Drive WebDAV : un serveur qui n'annonce pas la taille d'un fichier (`getcontentlength` absent ou invalide, plus de 18 chiffres ou non numérique) n'est plus pris pour un serveur où le fichier n'existe pas. La taille annoncée vaut alors 0 comme avant la version 2026.12.027 ; `None` reste réservé à un fichier introuvable (404) ou à un dossier. Un document présent sur un tel serveur redevient donc visible et reconnu par le contrôle d'existence, et la liste de l'arbre du drive rend de nouveau des tailles entières.

## 2026.12.027 — 2026-12-24

- Texte détaillé d'une résolution : un `colspan` ou `rowspan` de plus de 3 chiffres (une chaîne de plusieurs milliers de chiffres, par exemple) ne provoque plus d'erreur 500 à l'enregistrement ; la valeur est ignorée et la cellule n'est pas fusionnée, comme pour toute valeur hors 1 à 12. « 007 » vaut 7, « 0007 » vaut 1 ; un texte déjà stocké reste lisible sans changement. Autres valeurs numériques venues de l'extérieur : le `mandataire_id` du formulaire public (1 à 9 chiffres, sinon ignoré comme une valeur non numérique), l'en-tête `Content-Length` d'un envoi de document (1 à 18 chiffres, sinon refus 400 ou 413 avec le message existant), la version de format d'une sauvegarde importée (entier ou chaîne de 1 à 6 chiffres, sinon 422 « Sauvegarde invalide ») et la taille annoncée par un serveur WebDAV (1 à 18 chiffres, sinon taille inconnue) ne provoquent plus d'erreur 500.

## 2026.12.026 — 2026-12-23

- Texte détaillé d'une résolution : la limite d'un tableau (50 lignes × 12 colonnes) et le nombre de tableaux (20 au plus par texte) sont contrôlés PENDANT la reconstruction, et non plus après : une ligne de milliers de cellules `colspan=12` ou de nombreuses lignes sont refusées en 422 sans explosion mémoire ni processeur. Le texte détaillé est limité à 100 000 caractères (refus 422 en français). Un texte déjà stocké qui dépasserait ces limites reste affichable (ordre du jour, vote en ligne, PV) : ses tableaux sont retirés à l'affichage et le reste est conservé.

## 2026.12.025 — 2026-12-23

- Texte détaillé d'une résolution : tableaux simples pris en charge — bouton « Tableau » (3×3 avec ligne d'en-tête), collage depuis Excel, Word, LibreOffice ou une page web conservé, ajout/suppression de ligne ou de colonne, bascule de la ligne d'en-tête et suppression du tableau quand le curseur est dans un tableau. Aucune couleur, aucune fusion de cellules, aucun redimensionnement de colonnes. Le serveur conserve les balises table, thead, tbody, tr, th, td sans aucun attribut (colspan, rowspan, style, class, colwidth retirés), aplatit en texte un tableau imbriqué, une liste ou un titre dans une cellule, retire les balises de tableau orphelines et refuse en 422 un tableau de plus de 50 lignes × 12 colonnes. Le PV rend les tableaux en tableau reportlab (bordures fines, en-tête gras sur fond gris clair, retour à la ligne, en-tête répété sur plusieurs pages) ; l'écran les style dans la carte de la résolution, le vote en ligne et l'historique, avec défilement horizontal sur mobile.
- Documents : classement en dossiers — arbre libre de dossiers et sous-dossiers par copropriété (créer, renommer, déplacer, supprimer ; un dossier non vide n'est supprimé qu'avec déplacement de son contenu vers le dossier parent ou vers Divers), huit dossiers par défaut (Assemblées, Comptabilité, Contrats, Devis et factures, Diagnostics, Règlement de copropriété, Travaux, Divers), rangement automatique des documents par catégorie (PV et convocations → Assemblées, factures et devis → Devis et factures, contrats et assurances → Contrats, diagnostics → Diagnostics, inconnu → Divers ; la catégorie est conservée), écran Documents à deux volets (arbre des dossiers avec nombre de documents, liste du dossier sélectionné ou de tous les documents, recherche sur tous les dossiers avec chemin, téléversement dans le dossier courant, déplacement par glisser-déposer ou par « Déplacer vers… »), filtre par dossier dans la modale « Choisir dans Documents » des Messages, table des dossiers reprise par la sauvegarde avec reprise des anciennes sauvegardes (dossiers par défaut et rangement par catégorie).

## 2026.12.024 — 2026-12-23

- Messages aux copropriétaires : pièces jointes dans le formulaire d'envoi (section « Pièces jointes » avec « Joindre un fichier », plusieurs fichiers depuis l'ordinateur, et « Choisir dans Documents », modale listant les documents de la copropriété avec recherche par nom et filtre de catégorie, sélection multiple). Chaque pièce s'affiche avec son nom, sa taille et une croix pour la retirer. Les pièces sont jointes à chaque e-mail envoyé (multipart, type MIME deviné, nom accentué encodé correctement).
- Un fichier téléversé n'est pas ajouté à Documents par défaut ; la case « Enregistrer aussi dans Documents » l'y ajoute par le mécanisme de dépôt existant (mêmes types autorisés, même contrôle du contenu, même stockage drive/instance). Le libellé du document créé est le nom du fichier sans son extension.
- Limites contrôlées par le serveur et affichées à l'écran, refus 422 en français : 10 Mo au total par message, 10 pièces au plus, extensions d'exécutables et de scripts refusées (exe, bat, cmd, js, vbs, msi, scr, ps1, sh, jar…). Un document pris dans Documents doit appartenir à la copropriété (404 « Document introuvable » sinon). L'historique des messages enregistre les pièces (nom, taille, document_id) ; le fichier téléversé n'est pas recopié hors de Documents.

## 2026.12.023 — 2026-12-23

- Texte détaillé d'une résolution : éditeur visuel simple (gras, italique, souligné, listes à puces et numérotées, titre de niveau 3, paragraphe, retour à la ligne) à la place du champ texte. Stocké en HTML limité (p, br, strong, em, u, ul, ol, li, h3) que le serveur nettoie à l'écriture par liste blanche stricte (balises inconnues, attributs, scripts et styles retirés) ; un texte existant en clair est relu converti en paragraphes et retours à la ligne, sans perte. La mise en forme est rendue à l'écran (ordre du jour, vote en ligne, historique) et dans le PV (paragraphes reportlab, puces et numéros pour les listes).
- Ordre du jour : résolutions repliées par défaut (n°, titre, majorité, badge de statut, résultat Pour / Contre / Abst. en ‰, boutons Modifier et Supprimer), un clic sur la ligne la déplie ; bouton « Tout déplier / Tout replier » en haut de la liste, détail des votes par copropriétaire repliable dans une résolution dépliée, et second bouton « + Résolution » en bas de la liste.

## 2026.12.022 — 2026-12-23

- Votes en AG : la saisie se fait par copropriétaire et non plus lot par lot. Une tuile par propriétaire porte son nom, la liste de ses lots (lot principal puis annexes, « Lots 10, 3, 5 ») et le total de ses tantièmes pour la clé de la résolution ; un clic Pour / Contre / Abst. enregistre la même voix sur tous ses lots votants (art. 22 de la loi 65-557, une voix par quote-part). Les lots sans propriétaire gardent leur propre tuile. Quand les lots d'un copropriétaire portent des voix différentes (anciennes données), la tuile l'indique (« mixte ») et le clic les remet toutes d'accord.
- Historique : le « Détail des votes » d'une résolution terminée est regroupé par copropriétaire — une ligne par propriétaire avec ses lots, ses tantièmes cumulés et son vote (ou « Mixte » si ses lots diffèrent, détail au survol) ; un lot sans propriétaire reste sur sa ligne. Le pied indique le nombre de copropriétaires votants et de lots.

## 2026.12.021 — 2026-12-12

- Comptes par année : bouton « PDF » à côté des contrôles de l'écran, qui exporte exactement l'affichage — année choisie, mode « Année seule » ou « Cumul » — avec une ligne par copropriétaire (appelé, pas encore appelé s'il est non nul, aurait dû verser, a versé, reste en « doit X € » / « crédit X € » / « à jour ») et la ligne Total, en-tête de la copropriété, de l'exercice et du mode, date d'édition. Mêmes droits que l'API : le syndic obtient tout le monde, un copropriétaire seulement sa ligne. Même moteur et même style que le décompte des charges récupérables.
- Charges récupérables : case « Inclure le détail » à côté du bouton PDF, cochée par défaut. Décochée, le décompte ne contient que le récapitulatif et les totaux (paramètre `detail=0` de l'API) ; sans paramètre, le détail reste inclus.

## 2026.12.020 — 2026-12-12

- Fonds de travaux : la cotisation votée en AG peut être saisie par exercice comme un montant annuel global (Comptes, statut de l'exercice : « Cotisation fonds de travaux votée (€/an) »), réparti aux tantièmes généraux. Il prime sur le taux de la copropriété pour l'exercice où il est saisi ; une année passée garde donc son propre montant même si celui des années suivantes change. Sans montant, le comportement précédent reste appliqué (taux × budget voté, ou à défaut × charges réelles), et rien n'est dû avant « fonds de travaux depuis » ni si le fonds est inactif. Un avertissement signale un montant inférieur au minimum légal de 5 % du budget voté, sans le bloquer. Nouvelle génération des appels de provisions depuis le budget (4 trimestres par défaut) : la cotisation annuelle est divisée entre les appels, le dernier recevant le reste au centime, et la somme des parts vaut exactement le montant voté. Un appel manuel de provisions en porte sa quote-part du budget voté (montant voté × montant de l'appel / budget de l'exercice), plafonnée au reste à appeler ; sans budget voté, il porte tout ce qui reste à appeler. La résolution type « Cotisation au fonds de travaux » propose le montant de l'exercice suivant s'il est saisi, sinon le taux. Le montant est exporté et réimporté par la sauvegarde ; une ancienne archive sans la colonne s'importe toujours.

## 2026.12.019 — 2026-12-12

- Fonds de travaux : nouveau réglage facultatif « Fonds de travaux depuis l'exercice » (Réglages, onglet Copropriété, à côté du taux). Pour tout exercice antérieur à cette année, aucune cotisation n'est due ni manquante (cumul estimé, comptes par année, tableau de bord, modèle d'AG, appels de provisions) ; les appels déjà émis et les encaissements existants restent inchangés. Vide : comportement précédent, toutes les années. Le champ est exporté et réimporté par la sauvegarde.

## 2026.12.018 — 2026-12-12

- Régularisation des charges : une saisie de rattrapage peut porter une échéance déjà passée (échéance réelle de l'appel) à condition qu'elle ne soit pas antérieure à l'approbation des comptes de l'exercice ; sinon refus 422 qui cite la date d'approbation. Le champ « Échéance du complément » accepte une date passée (minimum : date d'approbation) et affiche « Échéance passée : le complément sera immédiatement exigible et compté en retard. » L'appel échu entre dans les soldes et le recouvrement comme tout appel échu.

## 2026.12.017 — 2026-12-09

- Information sur l'AG (onglet Convocation) : renvoi ciblé aux personnes choisies — liste complète des copropriétaires avec leur adresse actuelle, case à cocher et bouton « Renvoyer » par ligne (nouveau jeton, invitation et journal d'audit comme un renvoi normal), pour corriger une adresse sans renvoyer à tous ; envoi sans sélection inchangé.

## 2026.12.016 — 2026-12-09

- Sondage de dates : le syndic retient une heure libre à la minute dans une plage (« Autre heure… », la durée estimée doit y tenir) ou fixe la date hors du sondage (« Fixer la date sans le sondage… », avec confirmation, mention « date fixée hors sondage » et journal d'audit) ; dans les deux cas la date et l'heure de l'AG sont fixées, le sondage clos et l'AG reste en « projet », même sans aucune réponse ou après la date limite.

## 2026.12.015 — 2026-12-08

- Invitation d'accès : à la création d'un compte ou plus tard, lien d'activation envoyé par e-mail avec les explications, ou courrier PDF avec QR code ; l'invité choisit son mot de passe (30 jours, une seule fois).

## 2026.12.014 — 2026-12-08

- Charges récupérables : détail des dépenses de chaque nature de charges, d'un clic sur la ligne.

## 2026.12.013 — 2026-12-08

- Charges récupérables sur le locataire (décret n° 87-713) : taux récupérable par dépense (par défaut selon la catégorie), décompte annuel par copropriétaire au tableau de bord et PDF à remettre au locataire.

## 2026.12.012 — 2026-12-08

- Comptes par année : tableau lisible (colonnes alignées, « doit » / « crédit »), fiches sur téléphone.

## 2026.12.011 — 2026-12-08

- Comptes par année : au tableau de bord, appelé, payé, solde (dette ou crédit) et non appelé estimé de chaque copropriétaire, pour une année seule ou en cumul jusqu'à l'année choisie.

## 2026.12.010 — 2026-12-08

- Sondage de dates : relance automatique, 48 h avant la date limite, des copropriétaires qui n'ont pas répondu (une fois par date limite, réarmée si elle est repoussée).

## 2026.12.009 — 2026-12-07

- Sondage de dates : le syndic peut repousser la date limite, même passée, puis relancer ceux qui n'ont pas répondu ; le rappel automatique au syndic repart à la nouvelle date.

## 2026.12.008 — 2026-12-07

- Appel de travaux : un appel de fonds peut être de nature « travaux » (hors budget). Il est réparti aux tantièmes généraux ou sur une clé, sans cotisation au fonds de travaux, et la régularisation des charges ne le compte plus comme une provision.

## 2026.12.007 — 2026-12-07

- Cumul estimé par lot : en plus des charges non régularisées, les travaux sans appel de travaux et les cotisations au fonds de travaux non appelées (sans budget voté : taux × charges réelles). Colonnes « Non appelé » et « Estimé (cumul) » au tableau de bord.

## 2026.12.006 — 2026-12-07

- Soldes incomplets : le tableau de bord et le recouvrement signalent les exercices dont les charges ne sont pas encore régularisées (comptes non approuvés, ou aucun appel de provisions) et montrent le solde estimé de chaque lot (colonne « Estimé »).

## 2026.12.005 — 2026-12-01

- Frontend : react-router-dom 6.30.4 remplacé par react-router 7.18.7 (react-router-dom 7.18.7 conservé comme ré-export). La branche 6.x ne reçoit pas de correctif pour quatre avis de sécurité élevés qui faisaient échouer `npm audit --omit=dev --audit-level=high` : open redirect par barre oblique inversée dans `<Link>`/`useNavigate` (GHSA-wrjc-x8rr-h8h6), injection de constructeur via `deserializeErrors()` (GHSA-337j-9hxr-rhxg), open redirect par tabulation dans `redirect()` (GHSA-7m2v-44vx-v55w), ReDoS polynomial dans `matchPath`/`matchRoutes` (GHSA-x8j4-g9rr-8j87).
- Imports migrés vers le paquet canonique `react-router` dans les 11 fichiers qui importaient `react-router-dom` ; aucun autre changement d'appel (`Routes`, `Route`, `Navigate`, `Link`, `NavLink`, `Outlet`, `useNavigate`, `useParams`, `useLocation`, `useSearchParams`).
- Routage inchangé, y compris les routes récentes `ag`, `ag/historique`, `ag/:agId`, `ag/:agId/:etape` : le code n'utilisait aucun future flag v6 ni data router, et les redirections `replace` vers l'URL canonique restent en place. Vérifié au navigateur : connexion, menu, `/ag`, `/ag/historique`, `/ag/<id>/date`, bouton Retour, lien profond rechargé.
- Frontend seulement : aucun changement d'API, aucune migration.

## 2026.12.004 — 2026-12-01

- Mobile (< 768 px) : la barre latérale fixe de 224 px — qui ne laissait que ~166 px au contenu à 390 px, sur toutes les pages — est remplacée par une barre du haut portant le logo, le nom de la copropriété et un bouton ☰. Le bouton ouvre la navigation dans un panneau posé par-dessus le contenu, sur fond assombri ; le panneau se ferme par ✕, par un clic sur le fond, par la touche Échap et automatiquement après le choix d'une page. Le sélecteur de copropriété, le menu utilisateur et la déconnexion restent accessibles dans le panneau ; les deux affichages partagent le même rendu, aucune divergence de libellés possible.
- Accessibilité : bouton ☰ avec `aria-label`, `aria-expanded` et `aria-controls` ; panneau en `role="dialog"` + `aria-modal` ; focus renvoyé au bouton ☰ à la fermeture ; défilement de la page gelé tant que le panneau est ouvert.
- Au-dessus de 768 px : affichage strictement inchangé (barre latérale 224 px, mêmes libellés, mêmes séparateurs, mêmes marges) ; sous 768 px seulement, les marges latérales du contenu passent de 32 px à 16 px.
- Contrôle de débordement à 390 px (tableau de bord, lots, comptes, assemblées, documents, réglages) : `document.documentElement.scrollWidth` = 390 sur les six pages.
- Frontend seulement : aucun changement d'API, aucune migration.

## 2026.12.003 — 2026-12-01

- Historique : dans chaque AG terminée, chaque résolution se déplie pour montrer la majorité requise, le décompte pour/contre/abstention en tantièmes (‰) et le détail des votes par lot (numéro, tantièmes, voix) — en lecture seule, sans bouton de modification, de vote, de second vote ni case « amendée ».
- Aucune règle de visibilité changée : le détail affiché vient des `votes` que l'API renvoie déjà à tout membre de la copropriété (`lot_id`, `voix`) et de `GET /api/lots` (numéro, tantièmes). Aucun champ ajouté au backend, aucune migration. Le détail est par lot : l'API n'associe pas un vote à un nom de copropriétaire, aucun nom n'est donc affiché à côté d'un vote.
- Mobile : le tableau des votes tient à 390 px (trois colonnes, chiffres tabulaires, pas de défilement horizontal).

## 2026.12.002 — 2026-12-01

- Assemblées générales : la page passe en onglets — « À venir » (classement par statut : une AG non terminée y reste même si sa date est passée) et « Historique » (AG terminées, résumé par résolution avec les résultats et le lien du PV, bloc « Syndic et conseil syndical » en bas) ; chaque AG a quatre onglets « Date », « Ordre du jour », « Convocation », « Séance ». L'onglet vit dans le chemin de l'URL (`/ag/5/date`, `/ag/historique`) : partageable, rechargeable, et le bouton Retour revient à l'onglet précédent. `/ag` reste valable et ouvre l'unique AG à venir, ou l'historique quand il n'y en a plus.
- Onglet par défaut : sondage ouvert → Date ; AG du jour ou passée (hors consultation écrite) → Séance ; sinon Ordre du jour. Sondage ouvert dont la date limite est dépassée : Date pour le syndic, qui doit retenir un début ; Ordre du jour pour le copropriétaire, qui ne peut plus répondre.
- Aucun bloc retiré, aucune règle de visibilité changée : « Rejoindre la réunion » passe en tête de l'onglet Séance (copropriétaire compris) ; la liste des invitations reste dans Convocation avec sa condition d'affichage d'avant — l'onglet Convocation n'apparaît au copropriétaire que si cette liste lui est visible ; « Résolutions types » et « + Résolution » passent dans l'onglet Ordre du jour ; le PV reste accessible dans Séance. Deux états d'affichage nouveaux, sans formulaire : « date retenue » en lecture et « aucune date fixée ».
- E-mails : les liens vers l'application visent l'onglet utile — Séance pour « répondre en ligne » (Ordre du jour pour une consultation écrite), Date pour l'invitation et la relance du sondage de dates ; adresse publique absente ou AG sans identifiant : repli sur `/ag`, jamais `/ag/None/…`. Tests des liens par type d'AG.
- Frontend découpé : `pages/Ag.tsx` devient une coquille de routage, les onglets, la carte d'AG, l'historique et les modales vivent dans `pages/ag/`. Aucun changement d'API, aucune migration.
- Barres d'onglets (page AG et carte d'AG) : plus de barre de défilement verticale ni de flèches ▲▼ à droite sous Windows — la barre défile horizontalement sur mobile avec une barre de défilement masquée, le défilement tactile et à la molette reste actif.
- Historique : le PV d'une AG terminée est téléchargeable par tout copropriétaire de la copropriété, sans condition d'invitation (décision de Fred) ; l'AG d'une autre copropriété reste introuvable (404) et les conditions du PV d'une AG non terminée sont inchangées.

## 2026.12.001 — 2026-12-01

- Assemblées générales : quand le sondage de dates est encore ouvert, le bloc « Choix de la date » s'affiche en tête de la carte de l'AG, avant l'ordre du jour, pour tous les rôles ; le copropriétaire y lit « Indiquez vos disponibilités avant le … » avec la date limite, dans un encadré coloré.
- Carte d'AG : sections séparées par un titre et un filet — « Choix de la date », « Ordre du jour / Résolutions », puis réunion, informations et présences ; un sondage clos reste en bas, dans son encadré « sondage clos, date retenue ».
- Carte d'AG, doublons retirés : un seul titre « 📅 Choix de la date » (plus de « 📅 Sondage de dates — disponibilités » juste dessous) et un seul badge de statut, celui de l'en-tête de la carte, en ouvert comme en clos.
- Frontend seulement : aucun changement d'API, aucune migration.

## 2026.11.075 — 2026-11-30

- Planificateur, drive et sauvegardes : plus aucune connexion à la base n'est tenue pendant une I/O réseau longue — une session courte par unité de travail (copropriété, AG, sondage, fichier, sauvegarde) dans les relances automatiques, les rappels, la supervision et les alertes ; les transferts vers le drive et le rapatriement lisent les métadonnées, rendent la connexion, transfèrent, puis rouvrent une session pour enregistrer ; la vérification du drive, le test du drive et l'export ZIP lisent d'abord les données et la liste des fichiers, puis libèrent la connexion avant d'interroger le stockage ; la sauvegarde immédiate n'occupe plus de session pendant le ZIP ni l'upload ; le diagnostic d'exposition fait ses appels HTTP hors session ; le PDF de mise en demeure est rendu une fois la connexion rendue. L'import ZIP (restauration) reste en une seule transaction, tout ou rien, à dessein (issue #125).

## 2026.11.074 — 2026-11-30

- Envois d'e-mails : les envois en série (convocations et rappels automatiques, PV, relances manuelles, situation du fonds de travaux, messages groupés, invitations et relances du sondage de dates) ne tiennent plus de connexion à la base pendant les envois SMTP — destinataires, textes et pièces jointes sont lus dans une transaction courte, les envois partent hors session en ne manipulant que des données simples, puis invitations, historique, journal d'audit et dates d'envoi sont enregistrés dans une session courte (issue #125).

## 2026.11.073 — 2026-11-30

- Réglages → E-mails : l'e-mail de test SMTP part vers un destinataire choisi — par défaut l'adresse du compte connecté — et non plus vers l'adresse expéditeur, qui peut être fictive (`noreply@…`) ; un champ « Envoyer le test à » permet de la changer, une adresse invalide ou absente est refusée (422) avec un message explicite, et le message de confirmation indique l'adresse destinataire.

## 2026.11.072 — 2026-11-30

- Assemblées générales : le syndic invite par e-mail les copropriétaires au sondage de dates (plages proposées, durée estimée, date limite, lien vers l'AG), relance ceux qui n'ont pas répondu et voit avant l'envoi les destinataires et les adresses manquantes, puis les envois et les échecs ; chaque envoi est inscrit au journal d'audit.
- Sondage de dates : après la date limite, un rappel unique est envoyé au syndic (meilleur début calculé, lien vers l'AG), branché sur le planificateur des rappels ; l'invitation et la relance sont refusées (409) si le sondage est clos ou la date limite passée.
- Migration : trois colonnes de suivi sur `ag_sondages` (dernier envoi de l'invitation, dernière relance, rappel au syndic).

## 2026.11.071 — 2026-11-30

- Assemblées générales : créer une AG annuelle en sondage de dates n'affiche plus « La date de l'AG n'est pas fixée » — les résolutions types pré-cochées sont ajoutées à la suite du POST /api/ag, calculées sur le premier jour proposé au sondage (le formulaire affiche le même modèle) ; l'AG reste en « projet », sans date.
- Sondage de dates : sans date, les panneaux « Vote par correspondance » et « Notification du PV » ne sont plus chargés (le serveur les refuse) ; la garde de date reste en place pour la convocation, le PV, les présences et le vote en ligne.

# Changelog

## 2026.11.070 — 2026-11-30

- Assemblées générales : sondage de dates par intervalles — plages libres à la minute, durée estimée de l'AG pour tout le sondage (60 min par défaut, modifiable tant qu'aucune réponse n'existe), disponibilités saisies en intervalles (ex. 17h30-19h00), débuts candidats classés par nombre de personnes puis tantièmes puis le plus tôt, début retenu par le syndic (l'AG reste en « projet »).
- Migration : les réponses des sondages à créneaux d'une heure sont converties en intervalles (créneaux contigus fusionnés) ; durée estimée 60 min pour les sondages existants.

## 2026.11.069 — 2026-11-30

- Assemblées générales : sondage de dates à la création (propositions par plage horaire, créneaux d'une heure, date limite de réponse, disponibilités par copropriétaire, totaux personnes/tantièmes, meilleur créneau, validation par le syndic) ; convocation bloquée tant que la date n'est pas fixée.
- Sondage de dates : le syndic ajoute, modifie et supprime les plages horaires tant qu'aucune réponse n'existe ; dès la première réponse, l'écran indique que le sondage est figé et les refus du serveur (409, 422) s'affichent tels quels.

## 2026.11.068 — 2026-11-22

- Supervision externe : `/api/metrics` (Prometheus, jeton `COPRO_METRICS_TOKEN`), en-tête `X-Request-ID`, journaux JSON avec `COPRO_LOG_FORMAT=json`.

## 2026.11.067 — 2026-11-22

- Supervision : alertes par e-mail aux administrateurs (disque, mémoire, processeur, erreurs serveur, applicateur arrêté, sauvegarde en échec), rappel quotidien, e-mail « résolu » ; incidents dans « État du serveur ».

## 2026.11.066 — 2026-11-22

- Supervision : relevés toutes les 5 minutes (processeur, mémoire, disque, requêtes, erreurs, temps de réponse), gardés 7 jours ; carte « État du serveur » dans Réglages → Serveur.

## 2026.11.065 — 2026-11-22

- Documents : le contenu doit correspondre à l'extension (un exécutable renommé en .pdf est refusé). Diagnostic : contrôle de la clé secrète et rappel de sauvegarder le `.env`.

## 2026.11.064 — 2026-11-21

- Sécurité : dépendances sans faille connue (FastAPI 0.165, Starlette 1.10, PyJWT 2.15, cryptography 50, python-multipart 0.0.34, Vite 6.4.6) ; la CI vérifie ruff, pip-audit et npm audit. Tests de propriété sur les répartitions et les majorités.

## 2026.11.063 — 2026-11-21

- Tests : matrice des droits sur toutes les routes de l'API (publiques figées, non connecté, copropriétaire, syndic non administrateur, autre copropriété) ; README à jour.

## 2026.11.062 — 2026-11-21

- Réglages → Serveur : ressources du serveur (processeur, mémoire, disque) et détail par service (application, base de données, Jitsi), relevés par l'applicateur de mises à jour.

## 2026.11.061 — 2026-11-21

- AG : vote en direct en ligne ; le syndic ouvre puis clôt le vote de chaque résolution, les présents et les participants en visio votent depuis leur compte (pouvoirs compris), décompte en direct.

## 2026.11.060 — 2026-11-21

- Réunion en ligne : serveur Jitsi propre en option (réglage de la copropriété ; profil docker-compose « jitsi », éteint par défaut ; docs/jitsi.md).

## 2026.11.059 — 2026-11-21

- AG : réunion en ligne ; lien de visioconférence (ou salle Jitsi créée en un clic) dans l'e-mail d'information ; réponse « en visioconférence », comptée présente sur la feuille de présence et le PV.

## 2026.11.058 — 2026-11-21

- AG : mandats du syndic bénévole et du conseil syndical (durée, échéance, AG d'origine) ; enregistrés par la résolution adoptée ou saisis à la main ; alerte six mois avant la fin.

## 2026.11.057 — 2026-11-21

- AG : en modifiant une résolution, case « Effacer aussi les votes saisis » (en séance et par correspondance). Sans elle, les votes sont gardés et comptent au recalcul (revue de la 2026.11.056).

## 2026.11.056 — 2026-11-20

- AG : modifier l'objet, l'exercice, la majorité ou la clé d'une résolution déjà votée efface son résultat et retire l'approbation des comptes qu'elle avait reportée (revue de la 2026.11.055).

## 2026.11.055 — 2026-11-20

- AG : modifier ou supprimer une assemblée (et chaque résolution) depuis la page Assemblées ; la suppression retire aussi votes, réponses, pouvoirs et votes par correspondance ; une approbation des comptes votée à l'AG suit sa date.

## 2026.11.054 — 2026-11-20

- Messages : e-mails groupés du syndic aux copropriétaires (tous, une clé de répartition, une sélection), personnalisés, avec aperçu et historique.

## 2026.11.053 — 2026-11-20

- AG : une résolution peut être réservée aux lots d'une clé de répartition (art. 24, dernier alinéa) : seuls ces copropriétaires votent, avec leurs millièmes de la clé.

## 2026.11.052 — 2026-11-20

- Comptes : annexes comptables 1 à 5 en PDF pour l'approbation des comptes (état financier, compte de gestion général, opérations courantes par catégorie, travaux, opérations non clôturées) ; catégorie de charges sur chaque ligne de budget.

## 2026.11.051 — 2026-11-20

- AG : vote par correspondance — formulaires à joindre à la convocation, saisie des formulaires reçus (trois jours francs avant l'AG), abstention ou case vide comptée contre, « pour » sur une résolution amendée en séance compté défaillant, formulaire écarté si le copropriétaire est présent ou représenté ; feuille de présence et PV.

## 2026.11.050 — 2026-11-20

- Vente d'un lot : pré-état daté, état daté et projet d'opposition en PDF ; les anciens propriétaires qui doivent encore apparaissent dans Recouvrement.

## 2026.11.049 — 2026-11-20

- Montants : une opération et un appel de fonds ont un montant positif, une ligne de budget n'est jamais négative.
- Compte de gestion : annexe par lot limitée à l'exercice ; impayés des vendeurs de lots inclus (aussi dans le rapport annuel).
- Sécurité : l'adresse IP du client (journal, limitation des connexions) ne se falsifie plus par un en-tête.
- Approbation des comptes saisie à la main : tracée au journal et signalée comme telle.
- Fonds de travaux : texte de l'obligation légale précisé (art. 14-2-1).

## 2026.11.048 — 2026-11-20

- Vente d'un lot : transfert du lot et de ses annexes à l'acquéreur, coupure du décompte à la date de l'acte (décret 1967, art. 6-2) avec le compte du vendeur arrêté à cette date, encaissement de son solde après la vente, suivi de la notification et de l'avis de mutation (opposition sous 15 jours), annulation de la dernière vente.

## 2026.11.047 — 2026-11-20

- Banque : import des relevés bancaires (CSV, OFX, QIF) et rapprochement avec les opérations saisies — l'application propose (même montant à 10 jours près, paiement d'un copropriétaire réparti entre ses lots, facture à payer), le syndic valide ; création de l'opération depuis une ligne du relevé ; opérations saisies absentes du relevé signalées.
- README : liste des fonctionnalités mise à jour (documents sur le drive de la copropriété).

## 2026.11.046 — 2026-11-20

- AG annuelle : résolutions types proposées à la création (bureau de séance, comptes, quitus, budget, fonds de travaux, syndic bénévole, conseil syndical, seuils, plan pluriannuel de travaux), avec leur majorité et les montants connus ; bouton « Résolutions types » pour les ajouter ensuite.

## 2026.11.045 — 2026-11-20

- Import des lots depuis un tableur (CSV, Excel .xlsx, LibreOffice .ods) : numéro, tantièmes, désignation, type, surface, propriétaire (e-mail) et millièmes des clés de répartition ; vérification avant import, erreurs avec leur ligne, modèle à télécharger (page Lots).

## 2026.11.044 — 2026-11-19

- Charges spéciales : clés de répartition (bâtiment, ascenseur…) avec leurs millièmes par lot (page Lots) ; une clé par ligne de budget et par dépense commune ; un appel de provisions se partage comme le budget, clé par clé (ou sur une seule clé) ; régularisation et compte de gestion par clé (issue #65). Correctif : PDF d'une copropriété au nom accentué. Migration b4c5d6e7f8a9.

## 2026.11.043 — 2026-11-19

- Factures à payer : une dépense se saisit « à payer » avec une échéance ; elle compte dans les charges mais pas dans la banque jusqu'à « Marquer payée » (par la copropriété à la date du virement, ou de sa poche par quelqu'un : avance). Encart sur le tableau de bord du syndic, e-mail aux syndics 7 jours avant l'échéance puis en cas de retard. Migration a3b4c5d6e7f8.

## 2026.11.042 — 2026-11-19

- AG : chaque copropriétaire répond (présent, pouvoir à un autre copropriétaire, absent, ne sait pas) par le lien de l'e-mail ou depuis son compte, jusqu'à l'ouverture de l'AG. Pouvoirs contrôlés (art. 22 : jamais le syndic, trois au plus sauf sous 10 % des voix) et produits en PDF à signer ; tableau des présences, feuille de présence en PDF, présents et représentés dans le PV. Correctif : PV d'une copropriété au nom accentué. Migration f2a3b4c5d6e7.

## 2026.11.041 — 2026-11-19

- Avances : une dépense payée de sa poche par le syndic ou un copropriétaire (« Payée par », facture obligatoire) compte dans les charges mais pas dans la banque ; la copropriété la règle par un remboursement (virement) ou en la déduisant de ses charges, au choix. Carte « Avances à régler » dans Comptes, « Mes avances » sur le tableau de bord. Migration e1f2a3b4c5d6.

## 2026.11.040 — 2026-11-19

- Drive de la copropriété : le type de drive se choisit dans une liste (WebDAV ou Google Drive), les champs suivent. Pour Google Drive, l'ID client et le code secret de l'application Google se saisissent dans Proprietas, par copropriété (code secret chiffré, hors sauvegardes) ; le .env reste possible pour toute l'instance. L'URI de redirection à déclarer chez Google est affichée. Codes Google saisis par erreur dans le formulaire WebDAV : message clair (au lieu de l'erreur 405). Migration d0e1f2a3b4c5.

## 2026.11.039 — 2026-11-19

- Connexions (Réglages → Sécurité) : par défaut, la dernière connexion et le dernier échec de chaque compte ; historique complet activable (les copropriétés existantes l'ont activé). Blocage activable après des échecs d'affilée : 5 → 15 min, 10 → jusqu'au déblocage (réglable), comptes avec double authentification exemptés sauf réglage contraire. Déblocage par le syndic, l'administrateur de l'instance (Réglages → Serveur) ou `python -m app.cli.debloquer`. Migration c9d0e1f2a3b4.

## 2026.11.038 — 2026-11-19

- AG : l'e-mail d'information contient un lien personnel « J'ai bien reçu ce message » ; l'écran de l'AG montre qui a confirmé (ce n'est pas un accusé de réception de recommandé ; pas d'image de suivi). La mention sur la convocation officielle tient en une ligne, en bas du message. Migration b8c9d0e1f2a3.

## 2026.11.037 — 2026-11-19

- Drive : la carte du drive, le guide Google Drive et le README demandent un compte dédié à la copropriété (jamais le compte personnel du syndic), transmis au successeur au changement de syndic.

## 2026.11.036 — 2026-11-19

- RGPD : l'ancienne table « personnes » (écran « Lots & occupants » d'avant le modèle « zéro fiche ») est supprimée avec ses données, qui ne servaient plus (noms, e-mails, téléphones, adresses). Migration a7b8c9d0e1f2.
- README : feuille de route (charges spéciales et clés de répartition, OneDrive, envoi des recommandés).

## 2026.11.035 — 2026-11-19

- Drive : dépôts en attente activés par défaut, 50 Mo de place réservée (COPRO_DRIVE_ATTENTE_MO, réglable dans le .env ; 0 les désactive).

## 2026.11.034 — 2026-11-19

- Drive : option d'instance COPRO_DRIVE_ATTENTE_MO (Mo, 0 = désactivée par défaut) : un document déposé pendant une panne du drive est gardé sur le serveur (« En attente du drive ») et rangé sur le drive dès son retour (toutes les 5 minutes, ou bouton « Ranger maintenant »). Au-delà de la place fixée, le dépôt est refusé comme avant.

## 2026.11.033 — 2026-11-19

- Sauvegarde automatique sur le drive en échec : les syndics sont prévenus par e-mail (au premier échec, puis quand elle refonctionne) ; Google Drive : autorisation expirée expliquée.
- Heure : le conteneur est à l'heure de Paris (TZ=${TZ:-Europe/Paris}, réglable dans le .env) ; il était en UTC.
- Exercice de reprise (perte du serveur, restauration depuis le drive, panne du drive) joué sur 2026.11.032 : 43 vérifications, aucun écart ; script backend/scripts/exercice_reprise.py, compte rendu docs/exercice-reprise.md.
- Google Drive vérifié sur le vrai service (18/11/2026).

## 2026.11.032 — 2026-11-18

- Démarrage : pendant la migration de la base, /api/health répond déjà (phase « migration ») et le journal est daté (étapes et durées, battement toutes les 15 s, connexion qui bloque la migration sur PostgreSQL) — issue #79.

## 2026.11.031 — 2026-11-18

- Google Drive : « Reconnecter Google Drive » ne coupe plus l'accès (Google retirait l'autorisation du compte entier, nouveau jeton compris) ; le résultat d'un test ou du retour de Google s'affiche à l'écran

## 2026.11.030 — 2026-11-18

- Google Drive : après l'autorisation, Google ramène le syndic sur le nom par lequel il est venu (instance servie sous plusieurs noms) ; derrière un proxy TLS, l'adresse de retour est bien en https.

## 2026.11.029 — 2026-11-17

- Mises à jour : le téléchargement de la nouvelle image est retenté deux fois en cas de coupure réseau (vu sur un serveur : « TLS handshake timeout » vers ghcr.io). Après un échec, le dépôt revient sur la version en service, ce qui préserve la version précédente gardée pour le retour arrière.

## 2026.11.028 — 2026-11-17

- Drive de la copropriété : Google Drive, à l'essai (pas encore vérifié sur le vrai service). Proposé quand l'instance a déclaré son application Google (COPRO_GOOGLE_CLIENT_ID, COPRO_GOOGLE_CLIENT_SECRET ; guide dans le README). Le syndic se connecte à Google Drive depuis Réglages ; ensuite rangement, déplacement, vérification et sauvegardes fonctionnent comme avec WebDAV. Aucune migration.

## 2026.11.027 — 2026-11-17

- Drive de la copropriété : sauvegarde chiffrée déposée sur le drive (dossier Sauvegardes), chaque semaine ou à la demande, avec un mot de passe choisi dans Réglages ; les 8 plus récentes sont gardées ; un échec de la sauvegarde automatique s'affiche dans Réglages. Migration f0a1b2c3d4e5.
- Restauration : une sauvegarde prise sur le drive recrée la copropriété ; ses fichiers du drive redeviennent lisibles une fois le drive rebranché. README : section « Restaurer une copropriété ».
- Deux copropriétés d'une même instance ne peuvent pas partager un dossier du drive.

## 2026.11.026 — 2026-11-17

- Drive de la copropriété : « Déplacer vers le drive » range sur le drive les fichiers déposés avant son branchement ; « Vérifier le drive » liste les fichiers introuvables et « Retrouver par le contenu » relie un fichier renommé ou déplacé sur le drive à son document (sinon, liaison à la main) ; « Rapatrier sur le serveur » ramène les fichiers pour pouvoir débrancher le drive. Migration e9f0a1b2c3d4.
- Documents : si un fichier du drive est introuvable ou le drive éteint, la raison s'affiche dans la page.

## 2026.11.025 — 2026-11-16

- Drive de la copropriété (Réglages → Sauvegarde et stockage) : le syndic peut brancher un drive WebDAV (Nextcloud, ownCloud, Synology). Les fichiers déposés ensuite y sont rangés dans un dossier par catégorie, sous un nom lisible (« Proprietas/copropriété/Factures/2026-11-16 Facture.pdf »), et ne sont pas gardés sur le serveur. Les fichiers déjà déposés restent où ils sont. Migration d8e9f0a1b2c3.

## 2026.11.024 — 2026-11-16

- E-mails : serveur d'envoi de l'instance. Les variables COPRO_SMTP_HOST, COPRO_SMTP_PORT, COPRO_SMTP_USER, COPRO_SMTP_PASSWORD et COPRO_EMAIL_EXPEDITEUR du .env servent aux copropriétés qui n'ont pas saisi leur propre serveur ; Réglages → E-mails et relances indique lequel est utilisé (PR #70 et issue #69, merci à zorglube).
- E-mails : l'adresse citée dans les convocations est celle de la copropriété, sinon COPRO_FRONTEND_URL ; sans adresse réglée, plus de lien (l'adresse de la démo n'est plus utilisée par défaut).

## 2026.11.023 — 2026-11-16

- Docker Compose : le conteneur de l'application lit maintenant le .env. Les réglages COPRO_* (pool PostgreSQL, stockage S3, plafonds d'upload et d'import, conservation du journal, 2FA par défaut) n'étaient pas transmis ; ils le sont, après `docker compose up -d`.
- Import d'une sauvegarde : la taille une fois décompressée est plafonnée (COPRO_IMPORT_MAX_DECOMPRESSE_MB, 2000 Mo par défaut) ; une archive qui dépasse est refusée et rien n'est créé.

## 2026.11.022 — 2026-11-16

- Base PostgreSQL : pool de connexions réglable dans le .env (COPRO_DB_POOL_SIZE, COPRO_DB_MAX_OVERFLOW, COPRO_DB_POOL_TIMEOUT, COPRO_DB_POOL_RECYCLE ; 0 = sans pool), pour rester sous la limite des petites bases (issue #66).

## 2026.11.021 — 2026-11-16

- Historique : tableau « Soldes au 1er janvier ». Pour chaque année et chaque compte (syndicat, fonds de travaux) : relevé de la banque, solde calculé, écart, et écart de l'année, qui désigne l'année où une opération manque. Le relevé se saisit directement, avec ou sans état de l'historique. Migration c7d8e9f0a1b2 (les soldes déjà saisis sont repris).

## 2026.11.020 — 2026-11-12

- Tableau de bord : bloc « Sur les comptes » avec ce qui devrait être en banque d'après les opérations saisies (compte du syndicat, fonds de travaux, total), et d'où part le calcul.

## 2026.11.019 — 2026-11-09

- Régularisation des charges : les lots non séparables (cave, garage rattachés) sont régularisés ensemble, sur une seule ligne et une seule part d'appel au nom du lot principal.

## 2026.11.018 — 2026-11-09

- Historique : les soldes bancaires d'un état se saisissent ou se corrigent même après sa validation (ils ne changent pas les soldes des copropriétaires) ; la modification est inscrite au journal d'audit.

## 2026.11.017 — 2026-11-09

- Historique : chaque état peut porter le solde bancaire du compte du syndicat et celui du compte du fonds de travaux au 31 décembre. Entre deux états, solde de départ + encaissements − dépenses saisis est comparé à la banque (avertissement en cas d'écart, sans bloquer). La trésorerie affichée part du solde de la base. Migration b6c7d8e9f0a1.

## 2026.11.016 — 2026-11-09

- Historique : les lots non séparables (cave, garage rattachés) sont contrôlés par ensemble ; un copropriétaire qui paie tout sur son appartement ne crée plus d'écart entre l'appartement et la cave. « Une ligne par lot » ne prépare qu'une ligne par ensemble.

## 2026.11.015 — 2026-11-09

- Mises à jour : après un retour arrière, l'application automatique ne réinstalle plus la version quittée (elle reprend avec la version suivante, ou dès une mise à jour manuelle). Si une mise à jour a été faite par un ancien applicateur, la version précédente proposée est corrigée.

## 2026.11.014 — 2026-11-09

- Mises à jour : le serveur garde la nouvelle version et la précédente, les plus anciennes sont supprimées (place disque). Dans Réglages → Serveur, l'administrateur peut revenir à la version précédente (sauvegarde de la base et annulation des migrations plus récentes, retour automatique en cas d'échec) ou ne pas la conserver.

## 2026.11.013 — 2026-11-09

- Comptes : filtres (libellé, type, lot, catégorie, contrat, montant), colonnes Type et Contrat, tri sur chaque colonne ; sélection de plusieurs mouvements pour changer d'un coup l'exercice, le type, la catégorie ou le contrat.
- Sauvegarde : mot de passe facultatif (archive chiffrée AES-256, lisible avec 7-Zip) ; par défaut sans données personnelles (comptes « Compte 1 », « Compte 2 »… à compléter après l'import) ni fichiers ; données personnelles et fichiers seulement avec un mot de passe.
- Réglages : la page est découpée en onglets.

## 2026.11.012 — 2026-11-09

- Réglages : carte « Espace de stockage ». Le syndic voit la place prise par les documents de la copropriété ; l'administrateur de l'instance voit aussi le disque du serveur (utilisé, libre), la taille de la base et les documents de toute l'instance (stockage S3 : espace utilisé seulement).
- Publication : seule la dernière release et la dernière image restent sur GitHub (les tags git sont conservés). Les notes de release reprennent les 10 versions précédentes.

## 2026.11.011 — 2026-11-09

- Sauvegarde d'une copropriété (Réglages, syndic) : téléchargement d'une archive ZIP contenant toutes les données de la copropriété, ses comptes et les fichiers des documents ; import de cette archive, sur ce serveur ou un autre, en nouvelle copropriété (comptes existants réutilisés, sinon recréés avec leur mot de passe ; 2FA à réactiver si la clé du serveur diffère). Limite COPRO_IMPORT_MAX_MB (500 Mo par défaut).

## 2026.11.010 — 2026-11-09

- Mouvements : un mouvement peut être rattaché à un contrat et à une facture (un document existant, ou un nouveau fichier joint depuis le formulaire, rangé dans Documents). La liste des mouvements affiche le contrat et le lien vers la facture ; la page Contrats indique ce qui a été payé dans l'année pour chaque contrat. Migration a5b6c7d8e9f0.

## 2026.11.009 — 2026-11-09

- Lots non séparables : dans « Lots & occupants », une cave ou un garage peut être rattaché à son lot principal. L'ensemble a le même propriétaire et se suit comme une seule unité : tableau de bord, recouvrement (un dossier, une mise en demeure), relances, paiements et quittances. Un lot sans rattachement reste séparé. Migration f4a5b6c7d8e9.
- Quittances : seuls les paiements de l'exercice y figurent.

## 2026.11.008 — 2026-11-09

- Comptes : l'exercice d'un mouvement se choisit dans le formulaire (en création, il suit l'année de la date) et se corrige en modification. Les mouvements datés d'une autre année que l'exercice affiché sont signalés, et un bouton les déplace vers l'exercice de leur année. Chaque changement est inscrit au journal d'audit. Une dépense ne peut pas quitter ni rejoindre un exercice dont les charges sont déjà régularisées.

## 2026.11.007 — 2026-11-09

- Avances sur charges et sur travaux : un encaissement de catégorie « Fonds de travaux » (ou « Travaux ») ne paie que la part fonds de travaux des appels, et son excédent reste une avance travaux, jamais utilisée pour des charges. Les autres encaissements paient d'abord les charges. Le dossier de recouvrement affiche le dû et l'avance pour chaque nature. Dans « Paiement copropriétaire », chaque lot reçoit une part charges et une part travaux. Rien ne change pour les paiements déjà saisis en « Charges ».

## 2026.11.006 — 2026-11-09

- Comptes : bouton « Paiement copropriétaire » pour un virement qui couvre tous les lots d'un copropriétaire. L'application propose la répartition (les sommes dues les plus anciennes d'abord, l'excédent en avance sur le lot principal), le syndic peut la corriger, puis un encaissement est enregistré pour chaque lot. Chaque paiement est inscrit au journal d'audit.

## 2026.11.005 — 2026-11-09

- Comptes : bouton « Modifier » sur les mouvements (date, libellé, type, catégorie, montant, lot) et sur les lignes de budget ; chaque modification d'un mouvement est inscrite au journal d'audit, avec l'avant et l'après. Le formulaire de mouvement propose désormais « Dépense » par défaut. Type, catégorie, lot et appel sont contrôlés à la saisie.

## 2026.11.004 — 2026-11-09

- Historique : import CSV d'un état au 31 décembre (créé en brouillon), d'appels de fonds ou de paiements. Vérification préalable avec les erreurs par numéro de ligne, refus en bloc à la moindre erreur, et un fichier importé deux fois ne compte jamais double. Séparateur « ; » ou « , », montants à la française, fichiers UTF-8 ou Excel (Windows-1252).

## 2026.11.003 — 2026-11-09

- Reprise de l'historique (menu Historique, syndic) : saisie de ce que chaque copropriétaire devait au 
  31 décembre, par lot et par exercice d'origine (négatif = crédit). L'état validé le plus ancien sert de 
  base : il crée les appels « Reprise de solde », et les appels et encaissements datés jusqu'à sa date 
  n'entrent plus dans les soldes. Les états plus récents sont des points de contrôle, comparés lot par lot ; 
  on peut remonter d'année en année. Migration e2f3a4b5c6d7.
- Soldes par lot calculés en un seul endroit (soldes des lots, relances, comptes, compte de gestion, 
  rapport annuel).

## 2026.11.002 — 2026-11-05

- Stockage S3 : compatibilité Clever Cloud Cellar et autres services compatibles S3 hors AWS (issue #42). L'application refusait de démarrer avec l'erreur MissingContentLength : les fichiers partent désormais avec un Content-Length, sans encodage aws-chunked.

## 2026.11.001 — 2026-11-04

- Stockage des documents sur S3 (issue #11) : COPRO_STOCKAGE=s3 envoie les documents dans un bucket compatible S3 (AWS, Clever Cloud Cellar, OVH, Scaleway, MinIO…), configuré par les variables COPRO_S3_*. Le mode local reste le défaut : rien à faire sur les serveurs existants.
- Stockage vérifié au démarrage : un bucket absent, de mauvais identifiants ou un dossier en lecture seule empêchent de démarrer, avec un message explicite.
- Commande python -m app.cli.migrer_stockage pour copier les documents existants (local vers S3 ou inverse, --simulation ; la source n'est jamais supprimée). Procédure dans le README, section « Stockage des documents ».

## 2026.10.024 — 2026-10-25

- Régularisation des charges (loi du 10 juillet 1965, art. 14-1 ; décret du 17 mars 1967, art. 6-2, 3°) : une fois les comptes d'un exercice approuvés, la page Comptes compare par lot les provisions appelées aux charges réelles et enregistre un appel de régularisation (complément à payer ou trop-perçu crédité au copropriétaire actuel). Le fonds de travaux n'est pas régularisé. Migration d1e2f3a4b5c6.

## 2026.10.023 — 2026-10-25

- Délais (code de procédure civile, art. 642) : la fin du délai de contestation du PV et celle du délai de 30 jours de la mise en demeure (art. 19-2) sont reportées au premier jour ouvrable lorsqu'elles tombent un samedi, un dimanche ou un jour férié, y compris les jours fériés propres à l'Alsace-Moselle (selon le code postal de la copropriété).

## 2026.10.022 — 2026-10-25

- Notifications (décret n° 67-223, art. 64 à 64-4, rédaction du décret n° 2025-1292) : la LRAR n'est admise que si le copropriétaire a demandé la voie postale, pour le PV comme pour la mise en demeure ; la demande prend effet le 9e jour suivant sa réception (le jour même si elle est faite en assemblée), date de réception saisie par le syndic.
- Mise en demeure : la remise contre récépissé n'est plus acceptée (art. 64-3) ; la signification par commissaire de justice la remplace. Une ancienne saisie « remise » ne fait plus courir le délai de l'article 19-2.
- Fonds de travaux avec PPT (art. 14-2-1) : la cotisation minimale est le plus élevé de 2,5 % du plan et de 5 % du budget, et non leur somme (écran Travaux corrigé).
- Limiteur de connexion : mémoire bornée (pas d'entrée créée par une vérification, purge des entrées expirées).

## 2026.10.021 — 2026-10-25

- Notification du PV : une lettre recommandée électronique est refusée pour un copropriétaire qui a demandé la voie postale (art. 42-1) ; badge et option grisée dans l'interface.
- Notification du PV : le mode d'une lettre dont l'envoi est saisi ne peut plus être changé (correction en deux temps : effacer la date d'envoi, puis changer le mode).

## 2026.10.020 — 2026-10-25

- Voie postale : chaque copropriétaire (ou le syndic pour lui) peut demander à recevoir ses notifications par lettre recommandée papier ; la lettre recommandée électronique reste la règle (art. 42-1). Demande datée et tracée (migration c0d1e2f3a4b5).
- Notification du procès-verbal : liste des copropriétaires opposants ou défaillants (art. 42 al. 2), mode LRE ou LRAR, saisie de l'envoi et de la première présentation, date limite d'un mois et fin indicative du délai de contestation. Une notification envoyée n'est jamais modifiée.

## 2026.10.019 — 2026-10-25

- Consultation écrite : procès-verbal dédié, signé par le syndic, indiquant le sens du vote de chaque copropriétaire, avec mention des écrits de vote annexés.
- Recouvrement : l'aperçu de l'article 19-2 est ventilé en parts distinctes (provisions à échoir, restes des exercices précédents approuvés, arriéré échu de l'exercice, exercices non approuvés) dont la somme est le solde du lot : plus de double compte.

## 2026.10.018 — 2026-10-25

- Applicateur de mises à jour : vérifie l'espace disque avant toute modification (1,5 Go en build, 0,5 Go en pull, réglable par PROPRIETAS_MIN_FREE_GB) et refuse avec un message clair s'il manque de la place.
- Applicateur : après une mise à jour réussie, supprime les images Docker orphelines et, en stratégie build, le cache de construction.
- Applicateur : les valeurs du .env entre guillemets sont lues comme par Docker Compose.

## 2026.10.017 — 2026-10-25

- Fonds de travaux : référence corrigée en article 14-2-1 de la loi du 10 juillet 1965 (PDF de mise en demeure, e-mail de situation du fonds).
- Notifications : la lettre recommandée électronique est la règle ; la LRAR papier est réservée au copropriétaire qui a demandé la voie postale (loi de 1965, art. 42-1 ; décret n° 67-223, art. 64-1). Textes de convocation, e-mail du PV et écran AG.

## 2026.10.016 — 2026-10-24

- RGPD : mot de passe SMTP chiffré en base (clé dérivée de COPRO_SECRET_KEY ; les anciens mots de passe sont chiffrés au démarrage ; si la clé change, ressaisir le mot de passe).
- RGPD : purge quotidienne du journal d'audit et de l'IP et du navigateur de dernière connexion au-delà de COPRO_RETENTION_JOURNAL_MOIS (12 mois par défaut, 0 = jamais).
- RGPD : export « mes données » (droit d'accès) dans Réglages → Mes informations.
- Documentation : docs/rgpd.md et modèle d'information des copropriétaires.

## 2026.10.015 — 2026-10-24

- Approbation des comptes distincte de la clôture : date de l'AG saisie sur l'exercice (page Comptes) ou reportée par une résolution « approbation des comptes » adoptée (migration b9c0d1e2f3a4).
- Article 19-2 : les restes dus des exercices précédents ne sont retenus qu'après approbation des comptes ; les exercices non approuvés sont exclus et signalés. À faire : saisir la date d'approbation des exercices passés.
- Second vote (art. 25-1, 26-1) : l'objet de la résolution est conservé.

## 2026.10.014 — 2026-10-24

- Consultation écrite (art. 41-12) : réservée aux petites copropriétés (art. 41-8), décisions à l'unanimité des voix de tous les copropriétaires. Le budget prévisionnel et l'approbation des comptes en sont exclus (assemblée générale obligatoire).
- Résolutions : nouveau champ « Objet » (autre décision, budget prévisionnel, approbation des comptes), migration a8b9c0d1e2f3 ; les résolutions existantes reçoivent « autre ».

## 2026.10.013 — 2026-10-24

- Régime « petite copropriété » (art. 41-8) : seuls les lots de logements, bureaux et commerces sont comptés (caves, parkings et annexes exclus). Le critère du budget exige 3 exercices consécutifs budgétés : une copropriété sans historique n'est plus classée « petite » à tort. Détail affiché sur la page Comptes.
- Lots : nouveaux types maison, bureau et annexe ; type contrôlé à la saisie.

## 2026.10.012 — 2026-10-24

- Mise en demeure (art. 19-2) : le délai de 30 jours court à compter du lendemain de la première présentation (LRAR), de l'avis électronique (LRE) ou de la remise contre récépissé ; date à saisir dans le dossier (migration f3a4b5c6d7e8). Un e-mail simple n'est plus accepté comme mise en demeure ; la remise exige un récépissé. Intérêts au taux légal depuis la présentation.
- PDF de mise en demeure : point de départ du délai et cotisations du fonds de travaux.

## 2026.10.011 — 2026-10-24

- Assemblées : délai légal de convocation de 21 jours (art. 9 du décret n° 67-223) dans l'interface et pour l'e-mail automatique (migration : les AG à venir réglées sous 21 jours passent à 21).
- Les e-mails d'AG et de PV sont présentés comme une information : la convocation et la notification se font par lettre recommandée électronique, LRAR ou remise contre récépissé (décret n° 2025-1292). E-mail du PV corrigé (art. 42, al. 2).

## 2026.10.010 — 2026-10-24

- Documents : la limite de taille (COPRO_UPLOAD_MAX_MB) s'applique pendant la réception. Refus immédiat si la taille annoncée dépasse la limite ; sinon copie par bloc, sans jamais charger le fichier entier en mémoire.
- Tests de l'applicateur de mises à jour ignorés sous Windows (script réservé à l'hôte Linux).

## 2026.10.009 — 2026-10-24

- Lots : surface validée à la saisie (NaN, Infinity, négatif ou ≥ 100 000 m² refusés ; arrondi au centième de m²). Une valeur invalide déjà en base n'empêche plus l'affichage des lots.

## 2026.10.008 — 2026-10-24

- Un compte copropriétaire sans liaison reçoit une 404 au lieu de se voir créer une copropriété par une simple lecture (GET).
- Rapports de travail déplacés dans docs/rapports ; capture d'écran de la démo dans le README.

## 2026.10.007 — 2026-10-24

- Sécurité : le jeton de session n'est plus accepté dans l'URL (?token=) ; seuls l'en-tête Bearer et le cookie HttpOnly restent valables.

## 2026.10.006 — 2026-10-23

- Authentification : python-jose remplacé par PyJWT, passlib par bcrypt (bibliothèques maintenues). Sessions et mots de passe existants inchangés. Un hash illisible donne un refus (401) au lieu d'une erreur 500.

## 2026.10.005 — 2026-10-23

- Montants saisis : arrondis au centime (taux : 4 décimales) dès la validation, y compris sous SQLite ; 422 pour NaN, Infinity et valeurs hors limites (au lieu de 500).

## 2026.10.004 — 2026-10-22

- Image Docker publiée sur GHCR à chaque release ; stratégie « pull » de l'applicateur pour les petits serveurs (PROPRIETAS_UPDATE_STRATEGY=pull).

## 2026.10.003 — 2026-10-21

- PV conforme : noms et voix des opposants, abstentionnistes et défaillants (décret 1967, art. 17), date de l'AG, signatures président/secrétaire/scrutateurs, mention art. 42 al. 2 corrigée.
- Administrateurs de l'instance gérés dans Réglages (fin de COPRO_INSTANCE_ADMINS) ; migration d4e5f6a7b8c9.

## 2026.10.002 — 2026-10-21

- Système de mise à jour : version affichée dans l'interface, vérification des releases GitHub, mise à jour depuis Réglages → Mises à jour via l'applicateur de l'hôte (sauvegarde de la base avant chaque mise à jour).

## 2026.10.001 — 2026-10-20

### Montants monétaires (PR #12)
- Montants stockés en `Numeric(12,2)` et taux en `Numeric(7,4)` (migration `840f497d9a3c`, avec arrondi des données existantes).
- Calculs en `Decimal` de bout en bout, avec arrondi comptable ROUND_HALF_UP.
- Répartition par tantièmes au plus fort reste. Le fonds de travaux est calculé sur le total, puis réparti.

### Moteur de majorités (PR #13)
- Art. 22 al. 2 : réduction des voix du copropriétaire majoritaire.
- Art. 26 : double majorité (membres et 2/3 des voix).
- Passerelles art. 25-1 et 26-1 : second vote immédiat (API, interface, PV ; migration `c7a1e2b3d4f5`).
- Régime à 2 copropriétaires calculé sur les membres.

### Divers
- Fichiers `VERSION`, `CHANGELOG.md` et workflow de release automatique.
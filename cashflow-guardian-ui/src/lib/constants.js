export const DOC_STATUS = {
  UPLOADED: { label: 'Importé', tone: 'gray' },
  PROCESSING: { label: 'En traitement', tone: 'blue' },
  PENDING_REVIEW: { label: 'À vérifier', tone: 'orange' },
  VALIDATED: { label: 'Validé', tone: 'green' },
  REJECTED: { label: 'Rejeté', tone: 'red' },
  DUPLICATE: { label: 'Doublon', tone: 'gray' },
  FAILED: { label: 'Échec', tone: 'red' },
};

export const DOC_TYPES = {
  SUPPLIER_INVOICE: 'Facture fournisseur',
  CUSTOMER_INVOICE: 'Facture client',
  PAYMENT_RECEIPT: 'Reçu de paiement',
  BANK_STATEMENT: 'Relevé bancaire',
  EXCEL_TRANSACTIONS: 'Transactions Excel / CSV',
  EXPENSE_RECEIPT: 'Justificatif de dépense',
  UNKNOWN: 'Non classé',
};

export const FAMILY = {
  SUPPLIER_INVOICE: 'invoice', CUSTOMER_INVOICE: 'invoice', PAYMENT_RECEIPT: 'receipt',
  EXPENSE_RECEIPT: 'expense', BANK_STATEMENT: 'tabular', EXCEL_TRANSACTIONS: 'tabular',
};

export const FILE_KINDS = { PDF: 'PDF', IMAGE: 'Image', EXCEL: 'Excel', CSV: 'CSV' };

export const SEVERITY = {
  HIGH: { label: 'Élevé', tone: 'red' },
  MEDIUM: { label: 'Moyen', tone: 'orange' },
  LOW: { label: 'Faible', tone: 'yellow' },
  OK: { label: 'Aucun risque', tone: 'green' },
};

export const TREASURY_STATUS = {
  OK: { label: 'Correct', tone: 'green' },
  LOW: { label: "Sous le seuil d'alerte", tone: 'yellow' },
  CRITICAL: { label: 'Sous le seuil critique', tone: 'orange' },
  NEGATIVE: { label: 'Solde négatif', tone: 'red' },
};

export const ROLES = { ADMIN: 'Administrateur', FINANCIAL_MANAGER: 'Responsable financier', DIRECTOR: 'Dirigeant' };

export const INVOICE_STATUS = {
  OPEN: { label: 'Ouverte', tone: 'blue' },
  PARTIALLY_PAID: { label: 'Partiellement réglée', tone: 'yellow' },
  PAID: { label: 'Réglée', tone: 'green' },
};

export const DIRECTION = { PAYABLE: 'Dette fournisseur', RECEIVABLE: 'Créance client' };

export const TX_SOURCE = {
  BANK_STATEMENT: 'Relevé bancaire', EXCEL: 'Excel / CSV', PAYMENT_RECEIPT: 'Reçu de paiement', EXPENSE: 'Dépense',
};

export const FREQ = { WEEKLY: 'Hebdomadaire', MONTHLY: 'Mensuelle', QUARTERLY: 'Trimestrielle', YEARLY: 'Annuelle' };

export const ALERT_STATUS = {
  OPEN: { label: 'Ouverte', tone: 'red' },
  ACKNOWLEDGED: { label: 'Prise en compte', tone: 'yellow' },
  RESOLVED: { label: 'Résolue', tone: 'green' },
};

export const RISK_TYPES = {
  LIQUIDITY_SHORTAGE: 'Pénurie de liquidités',
  BALANCE_BELOW_THRESHOLD: 'Solde sous le seuil',
  LIQUIDITY_STRESS: 'Stress de paiement client',
  OVERDUE_RECEIVABLE: 'Créance échue',
  CUSTOMER_PAYS_LATE: 'Client en retard habituel',
  RECEIVABLE_CONCENTRATION: 'Concentration des créances',
  PAYABLES_CLUSTER: 'Dettes groupées',
  OVERDUE_PAYABLES: 'Dettes échues',
  EXPENSE_SURGE: 'Dépenses inhabituelles',
  LIQUIDITY_DECLINE: 'Baisse des liquidités',
  FORECAST_DEVIATION: 'Écart prévision / réalité',
};

export const RECO_KIND = {
  COLLECT: 'Encaissement', SUPPLIER_DELAY: 'Délai fournisseur', DEFER_EXPENSE: 'Report de dépense',
  ADVICE: 'Conseil', FINANCING: 'Financement',
};

export const RECO_STATUS = {
  PROPOSED: { label: 'Proposée', tone: 'blue' },
  ACCEPTED: { label: 'Acceptée', tone: 'green' },
  REJECTED: { label: 'Rejetée', tone: 'gray' },
  SUPERSEDED: { label: 'Remplacée', tone: 'gray' },
};

export const OUTCOME = {
  NO_ACTION: { label: 'Aucune action urgente', tone: 'green' },
  RESOLVED: { label: 'Le plan lève le risque', tone: 'green' },
  PARTIAL: { label: 'Plan partiel', tone: 'yellow' },
  NO_SOLUTION: { label: 'Aucune solution simulée', tone: 'red' },
  NO_DATA: { label: 'Données insuffisantes', tone: 'gray' },
};

export const VERDICT = {
  IMPROVED: { label: 'Amélioration', tone: 'green' },
  WORSENED: { label: 'Dégradation', tone: 'red' },
  UNCHANGED: { label: 'Sans effet', tone: 'gray' },
};

export const EVENT_KIND = {
  RECEIVABLE: 'Encaissement', PAYABLE: 'Paiement fournisseur', RECURRING_IN: 'Entrée récurrente',
  RECURRING_OUT: 'Sortie récurrente', SCENARIO_IN: 'Entrée exceptionnelle', SCENARIO_OUT: 'Dépense exceptionnelle',
};

export const ISSUE_TONE = { ERROR: 'red', WARNING: 'orange', INFO: 'blue' };
export const ISSUE_LABEL = { ERROR: 'Erreur bloquante', WARNING: 'Avertissement', INFO: 'Information' };
"""Configuration locale : python configurer.py. Aucun appel réseau."""
from getpass import getpass
from pathlib import Path
from ecotrajets import load_env

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    old = load_env(root / '.env')
    print('Entrée conserve la valeur existante. Les clés saisies restent invisibles.')
    contact = input('E-mail ou URL de contact Transitous : ').strip() or old.get('APP_CONTACT', '')
    ors = getpass('Clé gratuite HeiGIT / openrouteservice : ').strip() or old.get('ORS_API_KEY', '')
    impact = getpass('Clé Impact CO₂ (facultative pour le premier essai) : ').strip() or old.get('IMPACT_CO2_API_KEY', '')
    for value in (contact, ors, impact):
        if '\n' in value or '\r' in value:
            raise ValueError('Les valeurs doivent tenir sur une seule ligne.')
    (root / '.env').write_text(
        '# Configuration privée, exclue du dépôt Git.\n'
        f'APP_CONTACT={contact}\nORS_API_KEY={ors}\nIMPACT_CO2_API_KEY={impact}\n', encoding='utf-8')
    print('Configuration enregistrée dans .env. Aucune clé affichée.')

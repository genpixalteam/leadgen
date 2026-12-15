# Leadgen Categories & Verticals Reference

`leadgen` separates **what problem you are pitching** (`--vertical`) from **which business types to target** (`--category` / `-c`).

---

## 1. Verticals (`--vertical`)

A vertical defines the scoring rules, qualification criteria, and output columns.

| Vertical Key | Target / Pitch |
|---|---|
| `web_design` | Local businesses that need a website *(default)* |
| `outdated_site` | Businesses with a stale, outdated website |
| `no_ssl` | Businesses on `http://` only (need SSL) |
| `seo_audit` | Businesses with a weak/slow site (SEO & performance) |
| `booking_gap` | Service businesses with a site but no online booking |
| `ecommerce_ready` | Retail shops with a site but no online store |
| `social_only` | Businesses with only a social page (no real website) |
| `directory_only` | Businesses whose only presence is a directory listing |
| `social_media_mgmt` | Businesses to sell social-media management to |
| `email_security` | Businesses whose email can be spoofed (no SPF/DMARC) |
| `new_business` | Newly licensed/registered businesses with no website |
| `restaurants` | Restaurants & food businesses that need a website |
| `restaurant_menu_gap` | Restaurants with no online menu or ordering |
| `auto_services` | Auto-service shops that need a website |
| `beauty` | Beauty & personal-care shops that need a website |
| `fitness_wellness` | Fitness & wellness studios that need a website |
| `healthcare_web` | Healthcare providers that need a website |
| `home_services` | Home-service trades that need a website |
| `pet_services` | Pet-service businesses that need a website |
| `professional_services` | Professional-service firms that need a website |

---

## 2. Business Categories (`--category` / `-c`)

You can pass up to **12** business-type keywords. Free text is always accepted (e.g., `bakery`, `"hair salon"`, `jeweler`), and `leadgen` automatically expands singular/plural forms plus the built-in synonym groups below.

### Food & Drink
- **Restaurant**: `restaurant`, `diner`, `bistro`, `eatery`, `fast_food`, `pizzeria`, `pizza`
- **Cafe**: `cafe`, `coffee`, `coffee_shop`, `espresso`
- **Bakery**: `bakery`, `patisserie`
- **Bar**: `bar`, `pub`, `tavern`, `brewery`, `taproom`, `brewpub`
- **Winery**: `winery`, `wine`, `vineyard`, `tasting_room`

### Beauty & Wellness
- **Salon**: `salon`, `hair`, `hairdresser`, `hair_salon`, `barber`, `barbershop`, `beauty`, `beauty_salon`
- **Nails**: `nail`, `nails`, `nail_salon`
- **Spa**: `spa`, `massage`, `day_spa`

### Home & Trades
- **Plumber**: `plumber`, `plumbing`
- **Electrician**: `electrician`, `electrical`, `electric`
- **HVAC**: `hvac`, `heating`, `air_conditioning`, `heating_ventilation_air_conditioning`
- **Roofer**: `roofer`, `roofing`, `roof`
- **Contractor**: `contractor`, `general_contractor`, `builder`, `construction`, `carpenter`, `handyman`
- **Landscaper**: `landscaper`, `landscaping`, `landscape`, `gardener`, `lawn`, `tree_service`
- **Painter**: `painter`, `painting`
- **Cleaning**: `cleaning`, `cleaner`, `janitorial`, `maid`

### Automotive
- **Auto Repair**: `auto_repair`, `car_repair`, `mechanic`, `garage`, `auto_service`, `body_shop`, `tire`, `tyres`
- **Car Wash**: `car_wash`, `detailing`
- **Towing**: `towing`, `tow`, `wrecker`

### Healthcare & Pets
- **Dentist**: `dentist`, `dental`, `orthodontist`
- **Doctor / Clinic**: `doctor`, `doctors`, `physician`, `clinic`, `medical`, `family_medicine`, `general_practice`
- **Chiropractor**: `chiropractor`, `chiropractic`
- **Veterinary**: `veterinary`, `vet`, `veterinarian`, `animal_hospital`
- **Pet Services**: `pet`, `pet_grooming`, `groomer`, `kennel`, `pet_store`
- **Pharmacy**: `pharmacy`, `chemist`, `drugstore`

### Fitness & Lodging
- **Gym / Fitness**: `gym`, `fitness`, `fitness_centre`, `yoga`, `pilates`, `crossfit`
- **Hotel / Lodging**: `hotel`, `motel`, `inn`, `lodging`, `guest_house`, `bed_and_breakfast`

### Professional & Retail
- **Lawyer**: `lawyer`, `attorney`, `law`, `legal`
- **Accountant**: `accountant`, `accounting`, `tax`, `bookkeeper`, `cpa`
- **Real Estate**: `real_estate`, `realtor`, `real_estate_agent`, `estate_agent`
- **Insurance**: `insurance`
- **Photographer**: `photographer`, `photography`
- **Florist**: `florist`, `flowers`
- **Jeweler**: `jeweler`, `jewelry`

---

## 3. Examples

### Git Bash (`MINGW64` from `/d/leadgen`)

```bash
# Dentists and clinics in Vadodara
./generate.sh --limit 50 --name vadodara_medical --category dentist clinic

# Salons and spas in Vadodara
./generate.sh --limit 50 --name vadodara_beauty --category salon spa

# Restaurants using the restaurants vertical
./generate.sh --vertical restaurants --limit 50 --name vadodara_food

# Auto repair shops
./generate.sh --limit 50 --name vadodara_auto --category "auto repair"
```

### PowerShell

```powershell
D:\leadgen\generate.ps1 -Limit 50 -Name vadodara_medical -Category dentist, clinic
D:\leadgen\generate.ps1 -Vertical restaurants -Limit 50 -Name vadodara_food
```

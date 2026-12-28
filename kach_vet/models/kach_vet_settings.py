"""The values the plan says KPRL can change, on one settings screen. Each is a system parameter."""
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    kach_vet_fee_phone = fields.Float("Phone call fee", config_parameter="kach_vet.fee_phone")
    kach_vet_fee_video = fields.Float("Video call fee", config_parameter="kach_vet.fee_video")
    kach_vet_fee_visit = fields.Float("Farm visit fee", config_parameter="kach_vet.fee_visit")
    kach_vet_weeks_ahead = fields.Integer("Weeks bookable ahead", default=4, config_parameter="kach_vet.weeks_ahead")
    kach_vet_sla_urgent_hours = fields.Float("Urgent: first reply (hours)", default=1.0, config_parameter="kach_vet.sla_urgent_hours")
    kach_vet_sla_soon_hours = fields.Float("Within 24 hours: first reply (working hours)", default=4.0, config_parameter="kach_vet.sla_soon_hours")
    kach_vet_sla_routine_days = fields.Float("Routine: first reply (working days)", default=1.0, config_parameter="kach_vet.sla_routine_days")
    kach_vet_claim_urgent_minutes = fields.Float("Urgent: alert if unclaimed (minutes)", default=30.0, config_parameter="kach_vet.claim_urgent_minutes")
    kach_vet_claim_soon_hours = fields.Float("Within 24 hours: alert if unclaimed (working hours)", default=3.0, config_parameter="kach_vet.claim_soon_hours")
    kach_vet_mortality_poultry = fields.Float("Poultry: daily deaths above (%)", default=0.5, config_parameter="kach_vet.mortality_alert_poultry")
    kach_vet_mortality_other = fields.Float("Other animals: daily deaths above (%)", default=1.0, config_parameter="kach_vet.mortality_alert_other")
    kach_vet_mortality_factor = fields.Float("Or times the 7-day average", default=2.0, config_parameter="kach_vet.mortality_alert_average_factor")
    kach_vet_missing_record_days = fields.Integer("Days without a daily record", default=2, config_parameter="kach_vet.missing_record_days",
                                                  help="0 switches the reminder off for everyone.")
    kach_vet_low_stock = fields.Integer("Show \"Low stock\" at or below", default=10, config_parameter="kach_vet.low_stock")
    kach_vet_distributor_hours = fields.Float("Distributor must confirm within (hours)", default=24.0, config_parameter="kach_vet.distributor_hours")
    kach_vet_delivery_time = fields.Char("Delivery time shown at checkout", config_parameter="kach_vet.delivery_time")
    kach_vet_sms_quota = fields.Integer("SMS per customer per month", default=10, config_parameter="kach_vet.sms_monthly_quota")
    kach_vet_sms_unit_cost = fields.Float("Price of one SMS", config_parameter="kach_vet.sms_unit_cost")
    kach_vet_min_app_version = fields.Char("Minimum mobile app version", config_parameter="kach_vet.min_app_version")
    kach_vet_policy_version = fields.Char("Terms and Privacy Policy version", default="1.0", config_parameter="kach_vet.policy_version",
                                          help="Raising it asks every customer to agree again.")
    kach_vet_vet_hours = fields.Char("Vet hours shown in the app", default="Mon-Sat, 8 am-6 pm", config_parameter="kach_vet.vet_hours")
    kach_vet_support_phone = fields.Char("Support phone", config_parameter="kach_vet.support_phone")
    kach_vet_support_whatsapp = fields.Char("WhatsApp number", config_parameter="kach_vet.support_whatsapp")
    kach_vet_support_email = fields.Char("Support email", config_parameter="kach_vet.support_email")
    kach_vet_sales_phone = fields.Char("Sales phone", config_parameter="kach_vet.sales_phone")
    kach_vet_terms_url = fields.Char("Terms of Use link", config_parameter="kach_vet.terms_url")
    kach_vet_privacy_url = fields.Char("Privacy Policy link", config_parameter="kach_vet.privacy_url")
    kach_vet_about_url = fields.Char("About KPRL link", config_parameter="kach_vet.about_url")
    kach_vet_disclaimer = fields.Char("Product disclaimer", config_parameter="kach_vet.product_disclaimer",
                                      help="Empty: the standard text is shown.")

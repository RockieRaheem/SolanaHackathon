#![allow(unexpected_cfgs)]

use anchor_lang::prelude::*;
use anchor_lang::system_program::{transfer, Transfer};

// This compilation address is replaced with the deployment key by `anchor keys sync`
// before the first devnet deployment.
declare_id!("EnncNdrVmZuSwbenuXs9WeiRWWzVEGbaaFSu5JFEcGbM");

const CAMPAIGN_SEED: &[u8] = b"campaign";

#[program]
pub mod somafund_campaign {
    use super::*;

    /// Creates the immutable on-chain funding boundary for one public campaign.
    /// The verified school wallet signs, pays the one-time account rent, and is
    /// permanently recorded as both campaign authority and SOL recipient.
    pub fn initialize_campaign(
        ctx: Context<InitializeCampaign>,
        campaign_id: [u8; 32],
        target_lamports: u64,
    ) -> Result<()> {
        require!(target_lamports > 0, SomaFundError::InvalidTarget);

        let campaign = &mut ctx.accounts.campaign;
        campaign.version = Campaign::VERSION;
        campaign.campaign_id = campaign_id;
        campaign.authority = ctx.accounts.authority.key();
        campaign.recipient = ctx.accounts.authority.key();
        campaign.target_lamports = target_lamports;
        campaign.raised_lamports = 0;
        campaign.closed = false;
        campaign.bump = ctx.bumps.campaign;

        emit!(CampaignInitialized {
            campaign: campaign.key(),
            campaign_id,
            authority: campaign.authority,
            recipient: campaign.recipient,
            target_lamports,
        });
        Ok(())
    }

    /// Accepts an exact donation while the target remains open. SOL moves
    /// directly from donor to the verified school wallet; the program never
    /// takes custody. Reaching the target closes this campaign permanently.
    pub fn donate(
        ctx: Context<Donate>,
        _campaign_id: [u8; 32],
        amount_lamports: u64,
        checkout_hash: [u8; 32],
    ) -> Result<()> {
        let campaign = &ctx.accounts.campaign;
        let (new_total, closes_campaign) = contribution_result(
            campaign.raised_lamports,
            campaign.target_lamports,
            campaign.closed,
            amount_lamports,
        )?;

        transfer(
            CpiContext::new(
                ctx.accounts.system_program.key(),
                Transfer {
                    from: ctx.accounts.donor.to_account_info(),
                    to: ctx.accounts.recipient.to_account_info(),
                },
            ),
            amount_lamports,
        )?;

        let campaign = &mut ctx.accounts.campaign;
        campaign.raised_lamports = new_total;
        campaign.closed = closes_campaign;

        emit!(ContributionRecorded {
            campaign: campaign.key(),
            campaign_id: campaign.campaign_id,
            donor: ctx.accounts.donor.key(),
            recipient: campaign.recipient,
            checkout_hash,
            amount_lamports,
            raised_lamports: new_total,
            target_lamports: campaign.target_lamports,
            closed: closes_campaign,
        });
        Ok(())
    }
}

#[derive(Accounts)]
#[instruction(campaign_id: [u8; 32])]
pub struct InitializeCampaign<'info> {
    #[account(
        init,
        payer = authority,
        space = Campaign::SPACE,
        seeds = [CAMPAIGN_SEED, campaign_id.as_ref()],
        bump
    )]
    pub campaign: Account<'info, Campaign>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
#[instruction(campaign_id: [u8; 32])]
pub struct Donate<'info> {
    #[account(
        mut,
        seeds = [CAMPAIGN_SEED, campaign_id.as_ref()],
        bump = campaign.bump,
        constraint = campaign.campaign_id == campaign_id @ SomaFundError::CampaignMismatch,
        has_one = recipient @ SomaFundError::RecipientMismatch
    )]
    pub campaign: Account<'info, Campaign>,
    #[account(mut)]
    pub donor: Signer<'info>,
    #[account(mut)]
    pub recipient: SystemAccount<'info>,
    pub system_program: Program<'info, System>,
}

#[account]
pub struct Campaign {
    pub version: u8,
    pub campaign_id: [u8; 32],
    pub authority: Pubkey,
    pub recipient: Pubkey,
    pub target_lamports: u64,
    pub raised_lamports: u64,
    pub closed: bool,
    pub bump: u8,
}

impl Campaign {
    pub const VERSION: u8 = 1;
    pub const SPACE: usize = 8 + 1 + 32 + 32 + 32 + 8 + 8 + 1 + 1;
}

#[event]
pub struct CampaignInitialized {
    pub campaign: Pubkey,
    pub campaign_id: [u8; 32],
    pub authority: Pubkey,
    pub recipient: Pubkey,
    pub target_lamports: u64,
}

#[event]
pub struct ContributionRecorded {
    pub campaign: Pubkey,
    pub campaign_id: [u8; 32],
    pub donor: Pubkey,
    pub recipient: Pubkey,
    pub checkout_hash: [u8; 32],
    pub amount_lamports: u64,
    pub raised_lamports: u64,
    pub target_lamports: u64,
    pub closed: bool,
}

fn contribution_result(
    raised_lamports: u64,
    target_lamports: u64,
    closed: bool,
    amount_lamports: u64,
) -> Result<(u64, bool)> {
    require!(!closed, SomaFundError::CampaignClosed);
    require!(amount_lamports > 0, SomaFundError::InvalidContribution);
    let new_total = raised_lamports
        .checked_add(amount_lamports)
        .ok_or(SomaFundError::ArithmeticOverflow)?;
    require!(new_total <= target_lamports, SomaFundError::TargetExceeded);
    Ok((new_total, new_total == target_lamports))
}

#[error_code]
pub enum SomaFundError {
    #[msg("Campaign target must be greater than zero")]
    InvalidTarget,
    #[msg("Contribution must be greater than zero")]
    InvalidContribution,
    #[msg("This campaign has reached its target and is closed")]
    CampaignClosed,
    #[msg("Contribution would exceed the campaign target")]
    TargetExceeded,
    #[msg("Contribution total overflowed")]
    ArithmeticOverflow,
    #[msg("Campaign identifier does not match the campaign account")]
    CampaignMismatch,
    #[msg("Recipient is not the campaign's verified school wallet")]
    RecipientMismatch,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn partial_contribution_keeps_campaign_open() {
        assert_eq!(
            contribution_result(200, 1_000, false, 300).unwrap(),
            (500, false)
        );
    }

    #[test]
    fn exact_final_contribution_closes_campaign() {
        assert_eq!(
            contribution_result(700, 1_000, false, 300).unwrap(),
            (1_000, true)
        );
    }

    #[test]
    fn zero_over_target_closed_and_overflow_are_rejected() {
        assert!(contribution_result(0, 1_000, false, 0).is_err());
        assert!(contribution_result(900, 1_000, false, 101).is_err());
        assert!(contribution_result(1_000, 1_000, true, 1).is_err());
        assert!(contribution_result(u64::MAX, u64::MAX, false, 1).is_err());
    }
}
